from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
import logging
from app.core.security import validate_api_key, get_api_key_error
from app.core.config import settings
from jose import JWTError, jwt

logger = logging.getLogger(__name__)


class APIKeyMiddleware(BaseHTTPMiddleware):
    """
    Middleware to enforce API key authentication only on specific endpoints.
    JWT endpoints are completely separate and handled by their own dependencies.
    """
    
    def __init__(self, app, excluded_paths: list = None):
        super().__init__(app)
        # Exclude health, docs, and all auth endpoints from API key checks
        self.excluded_paths = excluded_paths or [
            "/health", 
            "/docs", 
            "/redoc", 
            "/openapi.json",
            "/auth/login",
            "/auth/refresh", 
            "/auth/me",
            "/auth/verify"
        ]
    
    async def dispatch(self, request: Request, call_next):
        # Check if path is excluded from authentication
        if request.url.path in self.excluded_paths:
            return await call_next(request)
        
        # For /api/* endpoints, require both API key AND JWT token
        if request.url.path.startswith("/api/"):
            return await self._validate_dual_auth(request, call_next)
        
        return await call_next(request)
    
    async def _validate_dual_auth(self, request: Request, call_next):
        """Validate both API key and JWT token"""
        
        # Check API key
        api_key = request.headers.get("x-api-key")
        if not api_key:
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing API Key"}
            )
        
        if not validate_api_key(api_key):
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid API Key"}
            )
        
        # Check JWT token
        auth_header = request.headers.get("authorization")
        if not auth_header or not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing Bearer Token"}
            )
        
        token = auth_header.split(" ")[1]
        if not self._validate_jwt_token(token):
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid Bearer Token"}
            )
        
        return await call_next(request)
    
    def _validate_jwt_token(self, token: str) -> bool:
        """Validate JWT token"""
        try:
            payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
            username = payload.get("sub")
            token_type = payload.get("type")
            return username is not None and token_type == "access"
        except JWTError:
            return False


def require_api_key(api_key: str = None):
    """
    Dependency function to require API key for specific endpoints.
    Can be used as an alternative to middleware for fine-grained control.
    """
    if not api_key or not validate_api_key(api_key):
        logger.warning("Invalid API key in dependency check")
        raise get_api_key_error()
    return True