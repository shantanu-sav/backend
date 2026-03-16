import sys
from pathlib import Path
#  Add the server root directory to Python path to access scraper module
server_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(server_root))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from .helper.auth import JWTMiddleware
from .api.v1.router.health_router import router as health_router
from .api.v1.router.generate_router import router as generate_router
from .api.v1.router.context_router import router as context_router
from .api.v1.router.file_router import router as file_router

from .api.v1.router.auth_router import router as auth_router
from .api.v1.router.user_router import router as user_router
from .api.v1.router.domain_router import router as domain_router

from .api.v1.router.project_router import router as project_router
from .api.v1.router.code_editor_router import router as code_editor_router
from .api.v1.router.workspace_router import router as workspace_router
from .api.v1.router.flow_router import router as flow_router
from .api.v1.router.memory_status_router import router as memory_status_router
from .api.v1.router.transcription_router import router as transcription_router
from .api.v1.router.git_router import router as git_router
from .api.v1.router.github_secrets_router import router as github_secrets_router
from .api.v1.router.simple_deploy_router import router as simple_deploy_router
from .api.v1.router.project_snapshot_router import router as project_snapshot_router
from .api.v1.router.ai_log_router import router as ai_log_router
from .api.v1.router.fly_deploy_router import router as fly_deploy_router
from .api.v1.router.third_party_secrets_router import router as third_party_secrets_router
from .api.v1.router.supabase_data_router import router as supabase_data_router
from .api.v1.router.orchestration_router import router as orchestration_router
from .api.v1.router.orchestration_session_router import router as orchestration_session_router
from .api.v1.router.intent_test_router import router as intent_test_router
from .core.config import settings, get_docs_config
from .core.logging_config import setup_logging
from .core.exceptions import (
    AppException,
    app_exception_handler,
    global_exception_handler,
)
from .core.constants import PRODUCTION_ENV
from .middleware.request_id import RequestIDMiddleware, LoggingContextFilter
from .middleware.idempotency import IdempotencyMiddleware
from .core.redis_client import RedisClient
import logging
import uvicorn
import os
from .core.redis_client import redis_client
import asyncio


# Configure logging using settings
setup_logging(
    log_level=settings.log_level,
    log_dir=settings.log_path,
    app_name="vibe_coder",
    compact=True,
    dev_mode=settings.debug,
)

# Setup logging context filter
root_logger = logging.getLogger()
if not any(isinstance(f, LoggingContextFilter) for f in root_logger.filters):
    context_filter = LoggingContextFilter()
    for handler in root_logger.handlers:
        handler.addFilter(context_filter)

logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(
    title=settings.app_name,
    description="AI-powered website builder backend",
    version="1.0.0",
    debug=settings.debug,
    **get_docs_config()
)

# Ensure app/static directory exists before mounting
os.makedirs("app/static", exist_ok=True)
app.mount("/preview", StaticFiles(directory="app/static", html=True), name="preview")

# Add middleware (order matters: first added = outermost = executed first)
# 1. Request ID tracking (outermost - adds request_id to all logs)
app.add_middleware(RequestIDMiddleware)

# 2. Idempotency middleware (before business logic, after request tracking)
app.add_middleware(IdempotencyMiddleware)

# 3. CORS (allow cross-origin requests)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

excluded_paths = [
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/auth/create_token",
    "/auth/refresh",
]

# Only expose test endpoints without JWT in debug or non-production environments
if settings.debug or getattr(settings, "env", None) != PRODUCTION_ENV:
    excluded_paths.extend(
        [
            "/test/intent",
            "/test/plan",
        ]
    )

app.add_middleware(
    JWTMiddleware,
    excluded_paths=excluded_paths,
)

# Register exception handlers
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(generate_router)
app.include_router(context_router)
app.include_router(file_router)
# app.include_router(knowledge_router)
app.include_router(user_router)
app.include_router(domain_router)
app.include_router(project_router)
app.include_router(code_editor_router)
app.include_router(workspace_router)
app.include_router(flow_router)
app.include_router(transcription_router)
app.include_router(git_router)
app.include_router(github_secrets_router)
app.include_router(simple_deploy_router)
app.include_router(project_snapshot_router)
app.include_router(ai_log_router)
app.include_router(fly_deploy_router)
app.include_router(third_party_secrets_router)
app.include_router(supabase_data_router)
app.include_router(orchestration_router)
app.include_router(orchestration_session_router)
if settings.debug:
    app.include_router(intent_test_router)
# app.include_router(memory_status_router)  # Add memory status router


# Background task for Redis health monitoring
async def redis_health_monitor():
    """Periodically check Redis connection and attempt reconnection if needed"""
    while True:
        try:
            await asyncio.sleep(60)  # Check every 60 seconds
            
            # Try to ensure connection
            is_healthy = await redis_client.ensure_connection()
            
            if is_healthy:
                logger.debug("🔄 Redis health check: OK")
            else:
                logger.warning("⚠️ Redis health check: FAILED - Connection unavailable")
                
        except Exception as e:
            logger.error(f"❌ Redis health monitor error: {e}")
            await asyncio.sleep(10)  # Wait before retry on error


# Startup and shutdown events
@app.on_event("startup")
async def startup():
    """Initialize application resources on startup"""
    logger.info("🚀 Vibe Coder API starting up")
    
    # Register orchestrator agents
    try:
        from app.orchestrator.agents import setup_agents
        setup_agents()
        logger.info("✅ Orchestrator agents registered")
    except Exception as e:
        logger.warning(f"⚠️ Orchestrator agent registration failed: {e}")
    
    # Log docs access config
    env = settings.environment.lower()
    if env == PRODUCTION_ENV:
        logger.info("📖 Docs: DISABLED")
    else:
        logger.info("📖 Docs: ENABLED")
    
    # Initialize Redis for idempotency and caching
    try:
        await redis_client.initialize()
        logger.info("✅ Redis initialized successfully (idempotency enabled)")
        
        # Start background health monitor
        asyncio.create_task(redis_health_monitor())
        logger.info("✅ Redis health monitor started")

        # Start HITL timeout resolver (auto-resolves expired interrupts)
        try:
            from app.orchestrator.hitl import start_timeout_resolver
            start_timeout_resolver()
            logger.info("✅ HITL timeout resolver started")
        except Exception as hitl_err:
            logger.warning(f"⚠️ HITL timeout resolver failed to start: {hitl_err}")
        
    except Exception as e:
        logger.warning(f"⚠️ Redis initialization failed (idempotency will degrade gracefully): {e}")
        # Don't fail startup for Redis issues - idempotency will gracefully degrade
    
    # Initialize database
    try:
        from app.models.database import init_db
        init_db()
        logger.info("✅ Database initialized successfully")
    except Exception as e:
        logger.error(f"❌ Database initialization failed: {e}")
        # Don't fail startup for database issues in development
        if not settings.debug:
            raise
    
    logger.info("🚀 Vibe Coder API started")


@app.on_event("shutdown")
async def shutdown():
    """Cleanup resources on shutdown"""
    logger.info("👋 Vibe Coder API shutting down")

    # Stop HITL timeout resolver
    try:
        from app.orchestrator.hitl import stop_timeout_resolver
        stop_timeout_resolver()
        logger.info("✅ HITL timeout resolver stopped")
    except Exception as e:
        logger.warning(f"⚠️ Error stopping HITL timeout resolver: {e}")
    
    # Close LangGraph PostgreSQL checkpointer connection pool
    try:
        from app.orchestrator.engine.checkpointer import close_checkpointer
        await close_checkpointer()
        logger.info("✅ LangGraph checkpointer closed")
    except Exception as e:
        logger.warning(f"⚠️ Error closing LangGraph checkpointer: {e}")
    
    # Clean up database connections
    try:
        from app.models.database import close_db
        close_db()
        logger.info("✅ Database connections closed")
    except Exception as e:
        logger.error(f"❌ Error closing database connections: {e}")
    
    logger.info("👋 Vibe Coder API shutdown complete")


# Run with uvicorn if executed directly
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", 8000)),
        reload=settings.debug,
        log_config=None,  # Use our custom logging
    )
