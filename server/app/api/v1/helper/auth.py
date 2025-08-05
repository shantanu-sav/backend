from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
import logging
from app.core.config import settings
from jose import JWTError, jwt

logger = logging.getLogger(__name__)


class JWTMiddleware(BaseHTTPMiddleware):
    """
    Middleware to enforce JWT token authentication on protected endpoints.
    """
    
    def __init__(self, app, excluded_paths: list = None):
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
    
    async def dispatch(self, request: Request, call_next):
        # Check if path is excluded from authentication
        if request.url.path in self.excluded_paths:
            return await call_next(request)
        
        # For /api/* endpoints, require JWT token
        if request.url.path.startswith("/api/"):
            return await self._validate_jwt_auth(request, call_next)
        
        return await call_next(request)
    
    async def _validate_jwt_auth(self, request: Request, call_next):
        """Validate JWT token"""
        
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