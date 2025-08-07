from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from .api.v1.helper.auth import JWTMiddleware
from .api.v1.router.health_router import router as health_router
from .api.v1.router.generate_router import router as generate_router
from .api.v1.router.auth_router import router as auth_router
from .core.config import settings
from .utils.utils import setup_logging
import logging
import uvicorn
import time


# Setup logging
setup_logging()
logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    version="1.0.0"
)

# Add request logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    
    # Log incoming request
    logger.info(f"Incoming request: {request.method} {request.url.path} from {request.client.host}")
    
    response = await call_next(request)
    
    # Log response
    process_time = time.time() - start_time
    logger.info(f"Response: {request.method} {request.url.path} - Status: {response.status_code} - Time: {process_time:.3f}s")
    
    return response

# Add CORS middleware with broader origin settings
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins in development
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Add JWT authentication middleware with updated excluded paths
app.add_middleware(
    JWTMiddleware,
    excluded_paths=[
        "/health", 
        "/docs", 
        "/redoc", 
        "/openapi.json", 
        "/auth/create_token", 
        "/auth/refresh",
        # For debugging, temporarily exclude this to test
        "/api/generate"
    ]
)

# Include routers
app.include_router(health_router)
app.include_router(generate_router)
app.include_router(auth_router)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
