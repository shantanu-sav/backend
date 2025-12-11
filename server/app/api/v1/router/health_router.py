from fastapi import APIRouter
from app.core.config import settings
import httpx
import os
from app.core.redis_client import RedisClient

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    """Health check endpoint - excluded from JWT authentication."""
    ip = httpx.get("https://api.ipify.org").text
    instance_id = os.getenv("FLY_MACHINE_ID", "unknown")
    return {"status": "healthy", "service": settings.app_name, "ip": ip, "instance_id": instance_id}


@router.get("/health/database")
async def database_health_check():
    """Database health check endpoint with connection pool status."""
    from app.models.database import get_db_health, get_db_stats
    
    try:
        health = get_db_health()
        stats = get_db_stats()
        
        return {
            "database": health,
            "details": stats,
            "service": settings.app_name
        }
    except Exception as e:
        return {
            "database": {"status": "unhealthy", "error": str(e)},
            "service": settings.app_name
        }


@router.get("/health/detailed")
async def detailed_health_check():
    """Comprehensive health check including all system components."""
    from app.models.database import get_db_health, get_db_stats
    
    health_data = {
        "service": settings.app_name,
        "status": "healthy",
        "checks": {}
    }
    
    # Database health
    try:
        db_health = get_db_health()
        db_stats = get_db_stats()
        health_data["checks"]["database"] = {
            "status": db_health.get("status", "unknown"),
            "pool_info": db_health,
            "connection_info": db_stats
        }
    except Exception as e:
        health_data["checks"]["database"] = {
            "status": "unhealthy",
            "error": str(e)
        }
        health_data["status"] = "degraded"
    
    # AI Models availability
    try:
        ai_status = "available" if (settings.openai_api_key or settings.anthropic_api_key) else "unavailable"
        health_data["checks"]["ai_models"] = {
            "status": ai_status,
            "openai": "configured" if settings.openai_api_key else "not_configured",
            "anthropic": "configured" if settings.anthropic_api_key else "not_configured"
        }
    except Exception as e:
        health_data["checks"]["ai_models"] = {
            "status": "error",
            "error": str(e)
        }
    
    # Authentication system
    try:
        auth_method = getattr(settings, 'auth_method', 'legacy')
        health_data["checks"]["authentication"] = {
            "status": "operational",
            "method": auth_method,
            "federated_configured": bool(getattr(settings, 'parent_website_url', None))
        }
    except Exception as e:
        health_data["checks"]["authentication"] = {
            "status": "error",
            "error": str(e)
        }
    
    # Redis health
    try:
        redis_client = RedisClient()
        redis_health = await redis_client.check_health()
        
        health_data["checks"]["redis"] = {
            "status": redis_health.get("status", "unknown"),
            "circuit_breaker": redis_health.get("circuit_breaker_state", "unknown"),
            "failure_count": redis_health.get("circuit_breaker_failures", 0)
        }
        
        if redis_health.get("status") != "healthy":
            health_data["status"] = "degraded"
            
    except Exception as e:
        health_data["checks"]["redis"] = {
            "status": "error",
            "error": str(e)
        }
        health_data["status"] = "degraded"
    
    return health_data
