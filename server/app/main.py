from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .api.v1.helper.auth import APIKeyMiddleware
from .api.v1.router.health_router import router as health_router
from .api.v1.router.generate_router import router as generate_router
from .api.v1.router.auth_router import router as auth_router
from .core.config import settings
from .utils.utils import setup_logging
import logging
import uvicorn


# Setup logging
setup_logging()
logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    version="1.0.0"
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure this properly for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add API Key authentication middleware
app.add_middleware(
    APIKeyMiddleware,
    excluded_paths=["/health", "/docs", "/redoc", "/openapi.json", "/auth/login", "/auth/refresh"]
)

# Include routers
app.include_router(health_router)
app.include_router(generate_router)
app.include_router(auth_router)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
