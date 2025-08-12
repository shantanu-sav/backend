import logging
import sys
import os
from datetime import datetime


def setup_logging():
    """
    Setup structured logging for the application.
    Optimized for Docker environments.
    """
    log_level = os.getenv('LOG_LEVEL', 'INFO').upper()
    
    # Configure logging for Docker (stdout/stderr)
    logging.basicConfig(
        level=getattr(logging, log_level),
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(sys.stdout)
        ],
        force=True  # Override any existing configuration
    )
    
    # Set specific log levels for better visibility
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)
    logging.getLogger("fastapi").setLevel(logging.INFO)
    
    # Enable app-specific logging
    logger = logging.getLogger(__name__)
    logger.info(f"Logging configured with level: {log_level}")


def log_request_info(method: str, path: str, client_ip: str, status_code: int):
    """
    Log request information for monitoring and debugging.
    """
    logger = logging.getLogger(__name__)
    logger.info(f"{method} {path} - {client_ip} - {status_code}")