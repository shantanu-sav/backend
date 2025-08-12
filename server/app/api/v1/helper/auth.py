from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.status import HTTP_401_UNAUTHORIZED
from typing import List, Optional
import jwt
from app.core.config import settings
import logging

logger = logging.getLogger(__name__)


class JWTMiddleware(BaseHTTPMiddleware):
    """
    Middleware to enforce JWT token authentication on protected endpoints.
    """
    
    def __init__(self, app, excluded_paths: Optional[List[str]] = None):
        super().__init__(app)
        # Exclude health, docs, and auth endpoints from JWT checks
        self.excluded_paths = excluded_paths or [
            "/health", 
            "/docs", 
            "/redoc", 
            "/openapi.json",
            "/auth/create_token",
            "/auth/refresh"
        ]
        logger.info(f"JWT Middleware initialized with excluded paths: {self.excluded_paths}")

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        
        # Log request path for debugging
        logger.debug(f"JWTMiddleware processing request path: {path}")
        
        # Always allow OPTIONS requests (for CORS preflight)
        if request.method == "OPTIONS":
            logger.debug(f"Allowing OPTIONS request to {path}")
            return await call_next(request)
        
        # Skip authentication for excluded paths
        if any(path.startswith(excluded) for excluded in self.excluded_paths):
            logger.debug(f"Path {path} is excluded from authentication")
            return await call_next(request)

        # Check for Authorization header
        auth_header = request.headers.get("Authorization")
        
        if not auth_header:
            logger.warning(f"No Authorization header in request to {path}")
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Missing Bearer Token"}
            )
        
        # Log the received auth header (don't log full token in production)
        token_parts = auth_header.split()
        if len(token_parts) == 2 and token_parts[0].lower() == "bearer":
            token = token_parts[1]
            logger.debug(f"Bearer token received for {path}: {token[:10]}...")
        else:
            logger.warning(f"Invalid Authorization header format: {auth_header[:15]}...")
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Invalid Bearer Token"}
            )
        
        try:
            # Verify and decode JWT token
            payload = jwt.decode(
                token, 
                settings.secret_key, 
                algorithms=["HS256"]
            )
            
            # Store user info in request state
            request.state.user = payload.get("sub")
            logger.debug(f"Token valid for user: {request.state.user}")
            
            return await call_next(request)
            
        except jwt.ExpiredSignatureError:
            logger.warning("Token has expired")
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Token has expired"}
            )
        except jwt.InvalidTokenError as e:
            logger.warning(f"Invalid token: {str(e)}")
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Invalid token"}
            )
        except Exception as e:
            logger.error(f"Error processing token: {str(e)}", exc_info=True)
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Authentication error"}
            )