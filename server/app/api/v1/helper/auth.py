from fastapi import Request, Depends, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.status import HTTP_401_UNAUTHORIZED
from typing import List, Optional
import jwt
from app.core.config import settings
from app.core.security import verify_token
from sqlalchemy.orm import Session
from app.models.database import get_db
import logging

logger = logging.getLogger(__name__)


class JWTMiddleware(BaseHTTPMiddleware):
    """
    Middleware to enforce JWT token authentication on protected endpoints.
    """

    def __init__(self, app, excluded_paths: Optional[List[str]] = None):
        super().__init__(app)
        self.excluded_paths = excluded_paths or [
            "/health",
            "/docs",
            "/redoc",
            "/openapi.json",
            "/auth/create_token",
            "/auth/refresh",
        ]
        logger.info(
            f"JWT Middleware initialized with excluded paths: {self.excluded_paths}"
        )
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
                content={"detail": "Missing Bearer Token"},
            )

        # Log the received auth header (don't log full token in production)
        token_parts = auth_header.split()
        if len(token_parts) == 2 and token_parts[0].lower() == "bearer":
            token = token_parts[1]
            logger.debug(f"Bearer token received for {path}: {token[:10]}...")
        else:
            logger.warning(
                f"Invalid Authorization header format: {auth_header[:15]}..."
            )
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Invalid Bearer Token"},
            )

        try:
            # Verify and decode JWT token
            payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])

            # Store user info in request state
            request.state.user = payload.get("sub")
            logger.debug(f"Token valid for user: {request.state.user}")

            return await call_next(request)

        except jwt.ExpiredSignatureError:
            logger.warning("Token has expired")
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Token has expired"},
            )
        except jwt.InvalidTokenError as e:
            logger.warning(f"Invalid token: {str(e)}")
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED, content={"detail": "Invalid token"}
            )
        except Exception as e:
            logger.error(f"Error processing token: {str(e)}", exc_info=True)
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"detail": "Authentication error"},
            )


# async def get_current_user(
#     current_user_data: dict = Depends(verify_token),
#     db: Session = Depends(get_db)
# ):
#     """Convert token verification result to User object for admin authentication"""
#     from app.models.user import User, VibeRole, UserStatus
    
#     username = current_user_data["username"]
    
#     # For admin authentication, create a virtual admin user object
#     if username == "admin":
#         # Create a virtual admin user
#         admin_user = User(
#             id=999,  # Virtual admin ID
#             parent_user_id=999,
#             parent_username="admin",
#             email="admin@vibe.com",
#             display_name="Admin User",
#             vibe_role=VibeRole.ADMIN,
#             status=UserStatus.ACTIVE,
#             api_requests_limit=999999,
#             api_requests_count=0
#         )
#         admin_user.is_admin = True
#         return admin_user
    
#     # For regular users, look them up in the database
#     user = db.query(User).filter(User.parent_username == username).first()
#     if not user:
#         raise HTTPException(status_code=404, detail="User not found")
#     return user
