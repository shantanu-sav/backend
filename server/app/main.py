from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles  # Add this import
from .api.v1.helper.auth import JWTMiddleware
from .api.v1.router.health_router import router as health_router
from .api.v1.router.generate_router import router as generate_router
from .api.v1.router.auth_router import router as auth_router
from .core.config import settings
from app.core.logging_config import setup_logging
from app.core.exceptions import (
    AppException,
    app_exception_handler,
    global_exception_handler
)
from app.middleware.request_id import RequestIDMiddleware, LoggingContextFilter
import logging
import uvicorn
import os


# Configure logging
setup_logging(
    log_level=os.getenv("LOG_LEVEL", "INFO"),
    log_dir=os.getenv("LOG_DIR", "logs"),
    app_name="vibe_coder",
    compact=True,
    dev_mode=os.getenv("ENV", "production") == "development"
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
    debug=settings.debug
)

# Ensure generated_sites directory exists before mounting
os.makedirs("generated_sites", exist_ok=True)

# Mount static files for preview (add this before middleware)
app.mount("/preview", StaticFiles(directory="generated_sites", html=True), name="preview")

# Add middleware
app.add_middleware(RequestIDMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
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
        "/preview",                # Exclude static preview root
        "/preview/",               # Exclude /preview/ (all subpaths)
    ]
)

# Register exception handlers
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(Exception, global_exception_handler)

app.include_router(health_router)
app.include_router(auth_router)  
app.include_router(generate_router)

# Startup and shutdown events
@app.on_event("startup")
async def startup():
    logger.info("🚀 Vibe Coder API started")

@app.on_event("shutdown")
async def shutdown():
    logger.info("👋 Vibe Coder API stopped")

# Run with uvicorn if executed directly
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", 8000)),
        reload=settings.debug,
        log_config=None
    )
async def shutdown():
    """Cleanup resources on shutdown"""
    logger.info("👋 Vibe Coder API shutting down")

# Run with uvicorn if executed directly
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", 8000)),
        reload=settings.debug,
        log_config=None  # Use our custom logging
    )
