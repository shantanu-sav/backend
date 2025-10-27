import sys
from pathlib import Path
#  Add the server root directory to Python path to access scraper module
server_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(server_root))

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from .helper.auth import JWTMiddleware
from .api.v1.router.health_router import router as health_router
from .api.v1.router.generate_router import router as generate_router
from .api.v1.router.context_router import router as context_router
from .api.v1.router.file_router import router as file_router

from .api.v1.router.auth_router import router as auth_router
from .api.v1.router.user_router import router as user_router
from .api.v1.router.domain_router import router as domain_router

from .api.v1.router.project_router import router as project_router
from .api.v1.router.workspace_router import router as workspace_router
from .api.v1.router.flow_router import router as flow_router
from .api.v1.router.memory_status_router import router as memory_status_router
from .api.v1.router.transcription_router import router as transcription_router
from .api.v1.router.git_router import router as git_router
from .api.v1.router.simple_deploy_router import router as simple_deploy_router
from .api.v1.router.project_snapshot_router import router as project_snapshot_router
from .core.config import settings
from .core.logging_config import setup_logging
from .core.exceptions import (
    AppException,
    app_exception_handler,
    global_exception_handler,
)
from .core.constants import PRODUCTION_ENV
from fastapi.exceptions import HTTPException
from .middleware.request_id import RequestIDMiddleware, LoggingContextFilter
import logging
import uvicorn
import os


# Configure logging using settings
setup_logging(
    log_level=settings.log_level,
    log_dir=os.getenv("LOG_DIR", "logs"),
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



# Configure documentation URLs based on environment
def get_docs_config():
    """Configure documentation URLs based on environment."""
    if settings.environment.lower() == PRODUCTION_ENV:
        # Completely disable docs in production
        return {
            "docs_url": None,
            "redoc_url": None,
            "openapi_url": None
        }
    else:
        # Enable docs for dev environments (will be IP-restricted via middleware)
        return {
            "docs_url": "/docs",
            "redoc_url": "/redoc",
            "openapi_url": "/openapi.json"
        }

# Create FastAPI app
docs_config = get_docs_config()
app = FastAPI(
    title=settings.app_name,
    description="AI-powered website builder backend",
    version="1.0.0",
    debug=settings.debug and settings.environment.lower() != PRODUCTION_ENV,  # Disable debug in production
    **docs_config
)

# Ensure app/static directory exists before mounting
os.makedirs("app/static", exist_ok=True)
app.mount("/preview", StaticFiles(directory="app/static", html=True), name="preview")

# Simple docs access control middleware
@app.middleware("http")
async def restrict_docs_access(request: Request, call_next):
    """Simple middleware to restrict documentation access based on environment"""
    path = request.url.path
    protected_paths = {"/docs", "/redoc", "/openapi.json"}
    
    if path in protected_paths:
        # Production: Block all access
        if settings.environment.lower() == PRODUCTION_ENV:
            correlation_id = getattr(request.state, "request_id", None)
            logger.warning(f"❌ Documentation access blocked in production for path: {path}")
            
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "DOCS_DISABLED",
                        "message": "Documentation disabled in production",
                        "request_id": correlation_id,
                    }
                },
            )
        
        # For all other environments (dev, staging, local), allow access
        logger.info(f"🔍 Docs access allowed for environment: {settings.environment}")
    
    return await call_next(request)

# Add middleware
app.add_middleware(RequestIDMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(
    JWTMiddleware,
    excluded_paths=[
        "/health",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/auth/create_token",
        "/auth/refresh",
    ],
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
app.include_router(workspace_router)
app.include_router(flow_router)
app.include_router(transcription_router)
app.include_router(git_router)
app.include_router(simple_deploy_router)
app.include_router(project_snapshot_router)
# app.include_router(memory_status_router)  # Add memory status router


# Startup and shutdown events
@app.on_event("startup")
async def startup():
    """Initialize application resources on startup"""
    logger.info("🚀 Vibe Coder API starting up")
    
    # Log docs access config
    env = settings.environment.lower()
    if env == PRODUCTION_ENV:
        logger.info("📖 Docs: DISABLED")
    else:
        logger.info("📖 Docs: ENABLED")
    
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
