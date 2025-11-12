"""
Retry helper for checkpoint operations with automatic retry on failure
"""

import asyncio
import logging
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import CheckpointStatus
from app.config.checkpoint_settings import CheckpointConfig

logger = logging.getLogger(__name__)


async def execute_checkpoint_with_retry(
    checkpoint_name: str,
    project_uid: str,
    job_type: str,
    operation_func
):
    """
    Execute operation with configurable retry on failure.
    
    Simple retry logic - data is already in memory, so just retry with same inputs.
    No need to fetch from database - the operation_func already has all the data it needs.
    
    Retry configuration is loaded from checkpoint_settings.py for easy management.
    
    Args:
        checkpoint_name: Name of checkpoint (e.g., "web_search", "ai_questions")
        project_uid: Project identifier
        job_type: "context" or "generation"
        operation_func: Async function to execute (should be a lambda or callable)
        
    Returns:
        Result from operation_func
        
    Raises:
        Exception if operation fails after all retry attempts
        
    Example:
        # Data is already in memory (formatted_prompt)
        result = await execute_checkpoint_with_retry(
            checkpoint_name="ai_questions",
            project_uid="abc123",
            job_type="context",
            operation_func=lambda: generate_questions(formatted_prompt)
        )
    """
    
    # Get checkpoint-specific configuration
    max_retries = CheckpointConfig.get_max_retries(checkpoint_name)
    retry_delay = CheckpointConfig.get_retry_delay(checkpoint_name)
    
    logger.info(f"📋 Checkpoint '{checkpoint_name}' config: max_retries={max_retries}, delay={retry_delay}s")
    
    for attempt in range(max_retries + 1):  # 0 = first try, 1+ = retries
        try:
            # Set status
            if attempt == 0:
                status = CheckpointStatus.PROCESSING
                message = f"Processing {checkpoint_name}..."
            else:
                status = CheckpointStatus.RETRYING
                message = f"Retrying {checkpoint_name} (attempt {attempt + 1}/{max_retries + 1})..."
            
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name=checkpoint_name,
                status=status,
                message=message,
                job_type=job_type
            )
            
            logger.info(f"📍 {checkpoint_name} - Attempt {attempt + 1}/{max_retries + 1}")
            
            # Execute operation (data already in memory via closure)
            result = await operation_func()
            
            # Mark as COMPLETED on success
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name=checkpoint_name,
                status=CheckpointStatus.COMPLETED,
                job_type=job_type
            )
            
            logger.info(f"✅ {checkpoint_name} completed successfully")
            return result
            
        except Exception as e:
            logger.error(f"❌ {checkpoint_name} failed (attempt {attempt + 1}): {e}", exc_info=True)
            
            # If this was the last attempt, mark as FAILED and raise
            if attempt >= max_retries:
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name=checkpoint_name,
                    status=CheckpointStatus.FAILED,
                    message=f"Failed after {max_retries + 1} attempts: {str(e)[:200]}",
                    job_type=job_type
                )
                logger.error(f"❌ {checkpoint_name} failed after {max_retries + 1} attempts")
                raise
            
            # Wait before retry (configurable delay)
            logger.info(f"🔄 Waiting {retry_delay} seconds before retrying {checkpoint_name}...")
            await asyncio.sleep(retry_delay)


            await asyncio.sleep(3)
