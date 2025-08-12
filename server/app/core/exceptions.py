from fastapi import Request, status
from fastapi.responses import JSONResponse
from typing import Any, Optional
import traceback
import logging

logger = logging.getLogger(__name__)

class AppException(Exception):
    """Base application exception"""
    def __init__(
        self,
        status_code: int,
        detail: str,
        error_code: Optional[str] = None
    ):
        self.status_code = status_code
        self.detail = detail
        self.error_code = error_code or "GENERIC_ERROR"
        super().__init__(detail)

class ValidationException(AppException):
    def __init__(self, detail: str):
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=detail,
            error_code="VALIDATION_ERROR"
        )

class NotFoundException(AppException):
    def __init__(self, detail: str):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
            error_code="NOT_FOUND"
        )

class UnauthorizedException(AppException):
    def __init__(self, detail: str = "Unauthorized"):
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
            error_code="UNAUTHORIZED"
        )

async def app_exception_handler(request: Request, exc: AppException):
    correlation_id = getattr(request.state, "request_id", None)
    
    # Clear error logging with full field names
    logger.error(
        f"{exc.error_code}: {exc.detail}",
        extra={
            "correlation_id": correlation_id,
            "path": request.url.path,
            "status_code": exc.status_code
        }
    )
    
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.error_code,
                "message": exc.detail,
                "request_id": correlation_id  # Full request ID
            }
        }
    )

async def global_exception_handler(request: Request, exc: Exception):
    correlation_id = getattr(request.state, "request_id", None)
    
    # Critical error logging with full context
    logger.critical(
        f"Unhandled exception: {exc.__class__.__name__}: {str(exc)}",
        extra={
            "correlation_id": correlation_id,
            "path": request.url.path
        }
    )
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "request_id": correlation_id
            }
        }
    )
