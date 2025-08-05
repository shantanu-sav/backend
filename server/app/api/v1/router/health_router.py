from fastapi import APIRouter
from app.core.config import settings

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    """Health check endpoint - excluded from JWT authentication."""
    return {"status": "healthy", "service": settings.app_name}
    """Health check endpoint with token authentication."""
    return {"status": "healthy", "service": settings.app_name}
