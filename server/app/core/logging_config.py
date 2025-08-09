import logging
import logging.handlers
import json
import sys
from pathlib import Path
from datetime import datetime
from typing import Any, Dict

_logging_configured = False

class CompactJSONFormatter(logging.Formatter):
    """Clean JSON formatter with full key names"""
    
    def format(self, record: logging.LogRecord) -> str:
        # Essential fields with full names
        log_obj: Dict[str, Any] = {
            "timestamp": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
            "level": record.levelname,
            "message": record.getMessage(),
        }
        
        # Add correlation ID if present
        if hasattr(record, "correlation_id") and record.correlation_id:
            log_obj["request_id"] = record.correlation_id
        
        # Add important context fields
        if hasattr(record, "path"):
            log_obj["path"] = record.path
        if hasattr(record, "status_code"):
            log_obj["status_code"] = record.status_code
        if hasattr(record, "method"):
            log_obj["method"] = record.method
        if hasattr(record, "duration_ms") and record.duration_ms:
            log_obj["duration_ms"] = round(record.duration_ms, 2)
        if hasattr(record, "user_id"):
            log_obj["user_id"] = record.user_id
            
        # Add error info if present
        if record.exc_info:
            log_obj["error"] = str(record.exc_info[1])
            log_obj["error_type"] = record.exc_info[0].__name__
            
        return json.dumps(log_obj)

class HumanReadableFormatter(logging.Formatter):
    """Human-readable format for development"""
    
    def format(self, record: logging.LogRecord) -> str:
        # Build readable format with full information
        parts = [
            datetime.utcnow().strftime("%H:%M:%S"),
            f"[{record.levelname}]",
        ]
        
        if hasattr(record, "correlation_id") and record.correlation_id:
            parts.append(f"[{record.correlation_id}]")
            
        parts.append(record.getMessage())
        
        # Add context with full names
        context = []
        if hasattr(record, "path"):
            context.append(f"path={record.path}")
        if hasattr(record, "status_code"):
            context.append(f"status={record.status_code}")
        if hasattr(record, "duration_ms"):
            context.append(f"duration={round(record.duration_ms, 2)}ms")
        if hasattr(record, "user_id"):
            context.append(f"user={record.user_id}")
            
        if context:
            parts.append(f"| {' | '.join(context)}")
            
        if record.exc_info:
            parts.append(f"\n  ERROR: {record.exc_info[0].__name__}: {record.exc_info[1]}")
            
        return " ".join(parts)

def setup_logging(
    log_level: str = "INFO",
    log_dir: str = "logs",
    app_name: str = "vibe_coder",
    compact: bool = True,
    dev_mode: bool = False
) -> None:
    """Configure structured logging with full field names"""
    
    global _logging_configured
    
    # Prevent duplicate configuration
    if _logging_configured:
        logging.getLogger(__name__).debug("Logging already configured, skipping...")
        return
    
    # Create logs directory
    log_path = Path(log_dir)
    log_path.mkdir(exist_ok=True)
    
    # Get root logger
    root_logger = logging.getLogger()
    
    # Clear ALL existing handlers to prevent duplicates
    for handler in root_logger.handlers[:]:
        handler.close()
        root_logger.removeHandler(handler)
    
    # Also clear handlers from specific loggers that might have them
    for logger_name in ['api', 'uvicorn', 'uvicorn.error', 'uvicorn.access']:
        logger = logging.getLogger(logger_name)
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)
    
    # Set log level
    root_logger.setLevel(getattr(logging, log_level.upper()))
    
    # Choose formatter based on mode
    if dev_mode:
        formatter = HumanReadableFormatter()
    else:
        formatter = CompactJSONFormatter()
    
    # Console handler (only one)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.set_name("console_handler")  # Name it to identify later
    root_logger.addHandler(console_handler)
    
    # File handler - only for production
    if not dev_mode:
        file_handler = logging.handlers.RotatingFileHandler(
            filename=log_path / f"{app_name}.log",
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=3
        )
        file_handler.setFormatter(CompactJSONFormatter())
        file_handler.set_name("file_handler")
        root_logger.addHandler(file_handler)
        
        # Error-only file
        error_handler = logging.handlers.RotatingFileHandler(
            filename=log_path / f"{app_name}_error.log",
            maxBytes=5 * 1024 * 1024,  # 5MB
            backupCount=2
        )
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(CompactJSONFormatter())
        error_handler.set_name("error_handler")
        root_logger.addHandler(error_handler)
    
    # Suppress noisy loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    
    # Ensure no propagation issues
    logging.getLogger("api").propagate = True
    
    # Mark as configured
    _logging_configured = True
    
    # Log that configuration is complete
    logging.getLogger(__name__).info(f"Logging configured successfully (level={log_level}, dev_mode={dev_mode})")
