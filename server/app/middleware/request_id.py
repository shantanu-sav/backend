from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import uuid
import logging
import time
import hashlib
from datetime import datetime
from app.core.logging_config import correlation_id_var, session_id_var, project_uid_var

# Get logger once at module level
api_logger = logging.getLogger("api")


def generate_deterministic_session_id(request: Request) -> str:
    """
    Generate deterministic session ID based on:
    - Client IP address
    - User-Agent (browser/device fingerprint)
    - Current date (YYYYMMDD)
    
    Same user + same device + same day = Same session ID
    
    Format: sess_{hash}_{date}
    Example: sess_a1b2c3d4_20260123
    """
    # 1. Get client IP (handle proxies)
    client_ip = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or request.headers.get("X-Real-IP", "")
        or (request.client.host if request.client else "unknown")
    )
    
    # 2. Get User-Agent (device/browser fingerprint)
    user_agent = request.headers.get("User-Agent", "unknown")
    
    # 3. Get today's date (YYYYMMDD format)
    today = datetime.utcnow().strftime("%Y%m%d")
    
    # 4. Combine all components into one string
    combined = f"{client_ip}:{user_agent}:{today}"
    
    # 5. Create deterministic hash (SHA-256 for security)
    hash_digest = hashlib.sha256(combined.encode()).hexdigest()
    
    # 6. Take first 8 characters for readability
    short_hash = hash_digest[:8]
    
    # 7. Create readable session ID
    session_id = f"sess_{short_hash}_{today}"
    
    return session_id


def get_or_create_session_id(request: Request) -> str:
    """
    Get session ID from (in priority order):
    1. X-Session-ID header (for mobile apps, REST clients)
    2. Cookie (for web browsers)
    3. Generate new deterministic ID
    
    This makes the API work for both REST clients and browsers.
    """
    # Priority 1: Check header (best for REST APIs)
    session_id = request.headers.get("X-Session-ID")
    if session_id:
        return session_id
    
    # Priority 2: Check cookie (browser support)
    session_id = request.cookies.get("session_id")
    if session_id:
        return session_id
    
    # Priority 3: Generate new deterministic session
    return generate_deterministic_session_id(request)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Lightweight middleware for request tracking"""

    async def dispatch(self, request: Request, call_next):
        # 1. Generate request ID (unique per request)
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        correlation_id_var.set(request_id)

        # 2. Get or create session ID (same for same user/day)
        session_id = get_or_create_session_id(request)
        request.state.session_id = session_id
        session_id_var.set(session_id)
        
        # 3. Extract project_uid from URL path or query params
        project_uid = None
        
        # Try to extract from path (e.g., /api/v1/vibe/generate/{project_uid})
        path_parts = request.url.path.split("/")
        for i, part in enumerate(path_parts):
            if part in ["generate", "sessions", "projects", "gencontext"] and i + 1 < len(path_parts):
                potential_uid = path_parts[i + 1]
                # project_uid is typically 6 characters
                if potential_uid and len(potential_uid) == 6 and potential_uid.isalnum():
                    project_uid = potential_uid
                    break
        
        # Try to extract from query params if not found in path
        if not project_uid:
            project_uid = request.query_params.get("project_uid")
        
        # Set project_uid in context if found
        if project_uid:
            request.state.project_uid = project_uid
            project_uid_var.set(project_uid)

        # Start timer
        start_time = time.time()

        # Process request
        response = await call_next(request)

        # Calculate duration
        duration_ms = (time.time() - start_time) * 1000

        # Log only important requests (skip health checks, static files)
        if not request.url.path.startswith(
            ("/health", "/docs", "/redoc", "/openapi.json")
        ):
            # Log based on status code
            if response.status_code >= 500:
                log_level = logging.ERROR
            elif response.status_code >= 400:
                log_level = logging.WARNING
            else:
                log_level = logging.INFO

            api_logger.log(
                log_level,
                f"{request.method} {request.url.path} -> {response.status_code}",
                extra={
                    "correlation_id": request_id,
                    "session_id": session_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )

        # Add IDs to response headers
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Session-ID"] = session_id
        
        # Set session cookie for browsers (24-hour expiry)
        if not request.cookies.get("session_id"):
            response.set_cookie(
                key="session_id",
                value=session_id,
                max_age=86400,  # 24 hours
                httponly=True,
                samesite="lax"
            )

        return response
