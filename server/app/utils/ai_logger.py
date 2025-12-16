"""
Utility wrapper for easy AI API logging integration
"""
import logging
from typing import Optional, Dict, Callable, Any
from functools import wraps
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def log_ai_call_wrapper(
    db: Session,
    user_id: int,
    project_uid: Optional[str],
    prompt_type: str,
    provider: str,
    metadata: Optional[Dict] = None
):
    """
    Wrapper to log AI API calls after they complete
    
    Args:
        db: Database session
        user_id: User ID making the call
        project_uid: Optional project UID
        prompt_type: Type of prompt (from PromptType enum)
        provider: AI provider name
        metadata: Dict with execution_time, input_tokens, output_tokens, model_name
    """
    if not metadata:
        logger.warning("No metadata provided for AI logging")
        return
    
    try:
        from app.services.v1.ai_log_service import log_ai_api_call
        
        log_ai_api_call(
            db=db,
            user_id=user_id,
            ai_provider=provider,
            model=metadata.get("model_name", "unknown"),
            prompt_type=prompt_type,
            execution_seconds=metadata.get("execution_time", 0.0),
            input_tokens=metadata.get("input_tokens"),
            output_tokens=metadata.get("output_tokens"),
            project_uid=project_uid
        )
    except Exception as e:
        logger.error(f"Failed to log AI API call: {e}")


class AICallLogger:
    """
    Context manager for logging AI API calls
    
    Usage:
        with AICallLogger(db, user_id, project_uid, "project_name_generation", "openai") as ai_logger:
            result, metadata = model_manager.query_model_question(prompt)
            ai_logger.set_metadata(metadata)
            return result
    """
    
    def __init__(
        self, 
        db: Session, 
        user_id: int, 
        project_uid: Optional[str],
        prompt_type: str,
        provider: str
    ):
        self.db = db
        self.user_id = user_id
        self.project_uid = project_uid
        self.prompt_type = prompt_type
        self.provider = provider
        self.metadata = None
        
    def set_metadata(self, metadata: Dict):
        """Set metadata after AI call completes"""
        self.metadata = metadata
        
    def __enter__(self):
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Log the AI call when exiting context"""
        if exc_type is None and self.metadata:
            log_ai_call_wrapper(
                self.db,
                self.user_id,
                self.project_uid,
                self.prompt_type,
                self.provider,
                self.metadata
            )
        return False  # Don't suppress exceptions
