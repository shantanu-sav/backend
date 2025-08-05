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
    
    # Create logs directory if it doesn't exist
    log_dir = '/app/logs' if os.path.exists('/app') else './logs'
    os.makedirs(log_dir, exist_ok=True)
    
    # Configure logging
    logging.basicConfig(
        level=getattr(logging, log_level),
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(f'{log_dir}/app.log')
        ]
    )
    
    # Set specific log levels
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("fastapi").setLevel(logging.INFO)
    
    # Disable some noisy loggers in production
    if log_level != 'DEBUG':
        logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def log_request_info(method: str, path: str, client_ip: str, status_code: int):
    """
    Log request information for monitoring and debugging.
    """
    logger = logging.getLogger(__name__)
    logger.info(f"{method} {path} - {client_ip} - {status_code}")
