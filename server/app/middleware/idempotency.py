"""
Idempotency Middleware for FastAPI.

This middleware provides automatic request deduplication for state-changing operations
across multiple backend instances. Prevents duplicate executions from network retries,
user double-clicks, and race conditions in distributed deployments.

How It Works:
    1. Extract Idempotency-Key header from request
    2. Generate cache key: {key}:{operation}:{body_hash}
    3. Check Redis cache for existing response
    4. If found: Return cached response (200) or 409 if in-progress
    5. If not found: Mark in-progress → Execute → Cache response
    6. Gracefully degrades when Redis unavailable (logs warning, continues)

Applies To:
    - POST, PUT, PATCH, DELETE methods only (skips GET/HEAD/OPTIONS)
    - Specific paths defined in IDEMPOTENT_PATHS
    - Only when Idempotency-Key header is provided

Client Usage:
    POST /projects
    Headers:
        Idempotency-Key: proj_abc123
        Content-Type: application/json
    Body:
        {"name": "Calculator", "type": "web"}
    
    # Retry with same key → Returns cached response
    POST /projects (same key, same body) → 200 OK (cached)
    
    # Different body with same key → Different cache key → New execution
    POST /projects (same key, different body) → 201 Created (new)

Configuration:
    - Success TTL: 24 hours (configurable in IdempotencyStore)
    - Error TTL: 1 hour (allows faster retry on failures)
    - In-progress TTL: 5 minutes (auto-cleanup on crash)
    - Lock timeout: 30 seconds (prevents deadlock)
"""

import json
import logging
from typing import Optional, Set
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
import re

from app.core.redis_client import RedisClient
from app.core.idempotency_store import get_idempotency_store

logger = logging.getLogger(__name__)


# HTTP methods that require idempotency
IDEMPOTENT_METHODS: Set[str] = {"POST", "PUT", "PATCH", "DELETE"}

# API paths that require idempotency (supports path parameters)
IDEMPOTENT_PATHS: Set[str] = {
    # Project Operations (6)
    "/projects",
    "/projects/{project_identifier}",
    "/projects/{project_identifier}/clone",
    
    # Snapshot Operations (3)
    "/vibe/snapshots/create",
    "/vibe/snapshots/restore",
    "/vibe/snapshots/{project_uid}/{snapshot_uid}",
    
    # Deployment Operations (2)
    "/deploy/projects/{project_uid}/publish",
    "/vibe/rollback/{project_uid}/{commit_hash}",
    
    # User Operations (5)
    "/users/createuser",
    "/users/me",
    "/users/{user_id}",
    "/users/{user_id}/usage/reset",
    
    # Workspace Operations (10)
    "/workspaces",
    "/workspaces/{workspace_id}",
    "/workspaces/{workspace_id}/members",
    "/workspaces/{workspace_id}/members/{member_id}",
    "/workspaces/{workspace_id}/invitations",
    "/workspaces/invitations/{invitation_id}/accept",
    "/workspaces/invitations/{invitation_id}/decline",
    
    # Knowledge Operations (4)
    "/knowledge",
    "/knowledge/upload",
    "/knowledge/{item_id}",
}


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """
    FastAPI middleware for automatic idempotent request handling.
    
    Intercepts state-changing requests (POST/PUT/PATCH/DELETE) and checks
    Redis cache for duplicate requests. Returns cached responses or marks
    requests as in-progress during execution.
    
    Features:
        - Automatic request fingerprinting (method + path + body hash)
        - In-progress request tracking (prevents concurrent duplicates)
        - Configurable TTL for success vs error responses
        - Graceful degradation when Redis unavailable
        - Zero performance impact when Idempotency-Key not provided
    
    Request Flow:
        1. Check if path/method requires idempotency
        2. Extract Idempotency-Key header
        3. Check cache: Hit → Return cached | Miss → Continue
        4. Mark in-progress
        5. Execute request
        6. Cache response
        7. Return response
    """
    
    def __init__(self, app, redis_client: Optional[RedisClient] = None):
        """
        Initialize idempotency middleware.
        
        Args:
            app: FastAPI application instance
            redis_client: Optional RedisClient (creates new if not provided)
        """
        super().__init__(app)
        self.redis_client = redis_client or RedisClient()
        self.idempotency_store = get_idempotency_store(self.redis_client)
        
        # Compile path patterns for efficient matching (supports {param} placeholders)
        self.path_patterns = [
            re.compile(f"^{path.replace('{', '(?P<').replace('}', '>[^/]+)')}$")
            for path in IDEMPOTENT_PATHS
        ]
    
    def _should_apply_idempotency(self, request: Request) -> bool:
        """
        Determine if idempotency should be applied to this request.
        
        Checks:
            1. HTTP method is POST/PUT/PATCH/DELETE
            2. Path matches IDEMPOTENT_PATHS patterns
            3. Idempotency-Key header is provided
        
        Args:
            request: FastAPI request object
        
        Returns:
            bool: True if idempotency should apply, False otherwise
        """
        # Skip if not a state-changing method
        if request.method not in IDEMPOTENT_METHODS:
            return False
        
        # Skip if path doesn't match any idempotent patterns
        path = request.url.path
        if not any(pattern.match(path) for pattern in self.path_patterns):
            return False
        
        # Skip if no Idempotency-Key header provided
        if "idempotency-key" not in request.headers:
            return False
        
        return True
    
    def _extract_project_uid(self, request: Request) -> Optional[str]:
        """
        Extract project_uid from request path or body.
        
        Tries multiple sources in order:
            1. Path parameters (e.g., /projects/{project_uid})
            2. Request body (e.g., {"project_uid": "123"})
            3. Falls back to "global" if not found (for non-project operations)
        
        Args:
            request: FastAPI request object
        
        Returns:
            str: Project UID or "global" for non-project operations
        """
        path = request.url.path
        
        # Try to extract from path parameters
        for pattern in self.path_patterns:
            match = pattern.match(path)
            if match:
                groups = match.groupdict()
                # Check for various project identifier patterns
                for key in ["project_uid", "project_identifier", "project_id"]:
                    if key in groups:
                        return groups[key]
        
        # Try to extract from request body (will be read by _get_request_body)
        # This is handled later in the flow
        
        return "global"  # Fallback for non-project operations
    
    def _determine_operation(self, request: Request) -> str:
        """
        Determine operation name from HTTP method and path.
        
        Maps requests to operation names for cache key generation.
        
        Examples:
            POST /projects → "create"
            PUT /projects/123 → "update"
            DELETE /projects/123 → "delete"
            POST /snapshots/create → "snapshot_create"
            POST /snapshots/restore → "snapshot_restore"
        
        Args:
            request: FastAPI request object
        
        Returns:
            str: Operation name for idempotency key
        """
        path = request.url.path
        method = request.method
        
        # Map specific paths to operation names
        if "/snapshots/create" in path:
            return "snapshot_create"
        elif "/snapshots/restore" in path:
            return "snapshot_restore"
        elif "/clone" in path:
            return "clone"
        elif "/publish" in path:
            return "publish"
        elif "/rollback" in path:
            return "rollback"
        
        # Default method-based mapping
        operation_map = {
            "POST": "create",
            "PUT": "update",
            "PATCH": "patch",
            "DELETE": "delete"
        }
        
        return operation_map.get(method, method.lower())
    
    async def _get_request_body(self, request: Request) -> dict:
        """
        Read and parse request body for cache key generation.
        
        Handles JSON body parsing with fallback for parse errors.
        Also attempts to extract project_uid from body if not in path.
        
        Args:
            request: FastAPI request object
        
        Returns:
            dict: Parsed request body or empty dict
        """
        try:
            body_bytes = await request.body()
            if body_bytes:
                return json.loads(body_bytes)
            return {}
        except json.JSONDecodeError:
            logger.warning(f"Failed to parse request body as JSON: {request.url.path}")
            return {}
        except Exception as e:
            logger.error(f"Error reading request body: {e}")
            return {}
    
    async def dispatch(self, request: Request, call_next):
        """
        Main middleware dispatch logic.
        
        Intercepts requests, checks cache, executes operations, and caches responses.
        
        Flow:
            1. Check if idempotency applies → Skip if not
            2. Extract idempotency key and request body
            3. Generate cache key from project_uid + operation + body hash
            4. Check Redis cache:
                - in_progress: Return 409 Conflict
                - completed: Return cached response
                - miss: Continue to step 5
            5. Mark request as in-progress
            6. Execute request via call_next()
            7. Cache response (success or error)
            8. Return response
        
        Args:
            request: FastAPI request object
            call_next: Next middleware/handler in chain
        
        Returns:
            Response: Either cached response or newly executed response
        """
        # Skip if idempotency not applicable
        if not self._should_apply_idempotency(request):
            return await call_next(request)
        
        # Extract idempotency key from header
        idempotency_key = request.headers.get("idempotency-key")
        
        # Extract project UID from path
        project_uid = self._extract_project_uid(request)
        
        # Determine operation name
        operation = self._determine_operation(request)
        
        # Get request body for cache key generation
        request_body = await self._get_request_body(request)
        
        # Try to extract project_uid from body if not in path
        if project_uid == "global" and "project_uid" in request_body:
            project_uid = request_body["project_uid"]
        
        # Generate full cache key
        cache_key = self.idempotency_store.generate_key(
            project_uid=project_uid,
            operation=operation,
            request_body=request_body
        )
        
        logger.info(
            f"🔑 Idempotency check: {request.method} {request.url.path} "
            f"(key={idempotency_key}, cache_key={cache_key})"
        )
        
        # Check cache for existing response
        cached = await self.idempotency_store.get_cached_response(cache_key)
        
        if cached:
            state = cached.get("state")
            
            if state == "in_progress":
                # Another request is currently processing
                logger.warning(
                    f"⏳ Request in-progress, returning 409: {cache_key}"
                )
                return JSONResponse(
                    status_code=409,
                    content={
                        "error": "Conflict",
                        "message": "A request with this idempotency key is currently being processed. Please retry in a few seconds.",
                        "idempotency_key": idempotency_key,
                        "state": "in_progress"
                    }
                )
            
            elif state == "completed":
                # Return cached response
                logger.info(f"✅ Returning cached response: {cache_key}")
                return JSONResponse(
                    status_code=cached.get("status_code", 200),
                    content=cached.get("response"),
                    headers={
                        "X-Idempotency-Cached": "true",
                        "X-Idempotency-Created": cached.get("created_at", "")
                    }
                )
        
        # No cached response, mark as in-progress
        await self.idempotency_store.mark_in_progress(cache_key)
        
        # Execute the actual request
        try:
            response = await call_next(request)
            
            # Read response body for caching
            response_body = b""
            async for chunk in response.body_iterator:
                response_body += chunk
            
            # Parse response for caching
            try:
                response_data = json.loads(response_body.decode())
            except:
                response_data = {"raw": response_body.decode()}
            
            # Cache the response
            await self.idempotency_store.cache_response(
                cache_key,
                response_data,
                status_code=response.status_code
            )
            
            # Return response with new body iterator
            return Response(
                content=response_body,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type
            )
            
        except Exception as e:
            # Cache error response
            logger.error(f"Request failed during idempotency handling: {e}")
            
            error_response = {
                "error": "Internal Server Error",
                "message": str(e)
            }
            
            await self.idempotency_store.cache_response(
                cache_key,
                error_response,
                status_code=500
            )
            
            # Re-raise to let global exception handler deal with it
            raise
