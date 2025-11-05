"""
ARQ worker for context generation tasks.

This worker handles business context generation with progress streaming.
"""

import json
import time
import logging
import os
from arq import cron
from arq.connections import RedisSettings
from app.core.redis_client import get_redis
from app.services.v1.context_service import context_service
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import SessionStatus

logger = logging.getLogger(__name__)


async def context_generation_task(
    ctx,
    project_uid: str,
    prompt: str,
    user_id: int,
    project_id: int,
    workspace_id: int,
    isqa: bool = False,
    questions: str = None
):
    """
    ARQ background task for context generation.
    
    Yields events:
    - context_started
    - web_search_complete
    - scraping_complete
    - questions_complete (with data)
    - context_complete
    - error (if failed)
    """
    redis = await get_redis()
    session_id = f"context_{project_uid}"
    
    try:
        logger.info(f"🚀 Context worker started for {project_uid}")
        
        # Publish start event
        await _publish_event(redis, session_id, {
            "type": "context_started",
            "data": {"message": "Context generation started", "project_uid": project_uid}
        })
        
        # Update session status
        await SessionService.update_status(session_id, SessionStatus.PROCESSING)
        
        # Call context service (streams events by default)
        async for event_data in context_service.generate_business_context(
            user_prompt=prompt,
            project_uid=project_uid,
            project_id=project_id,
            user_id=user_id,
            workspace_id=workspace_id,
            isqa=isqa,
            questions=questions
        ):
            # Check stop flag
            if await redis.exists(f"stop:{session_id}"):
                logger.info(f"⛔ Stop requested for {session_id}")
                await SessionService.update_status(session_id, SessionStatus.STOPPED)
                await _publish_event(redis, session_id, {
                    "type": "stopped",
                    "data": {"message": "Context generation stopped by user"}
                })
                break
            
            # Publish event to Redis Stream + Pub/Sub
            await _publish_event(redis, session_id, event_data)
        
        # Mark as completed
        await SessionService.update_status(session_id, SessionStatus.COMPLETED)
        
        logger.info(f"✅ Context worker completed for {project_uid}")
        
        return {
            "success": True,
            "project_uid": project_uid
        }
        
    except Exception as e:
        logger.error(f"❌ Context worker error for {session_id}: {e}", exc_info=True)
        
        # Update session with error
        await SessionService.update_status(session_id, SessionStatus.FAILED, error=str(e))
        
        # Publish error event
        await _publish_event(redis, session_id, {
            "type": "error",
            "data": {"message": f"Context generation failed: {str(e)}", "error": True}
        })
        
        return {
            "success": False,
            "project_uid": project_uid,
            "error": str(e)
        }


async def _publish_event(redis, session_id: str, event_data: dict):
    """Publish event to both Redis Stream and Pub/Sub"""
    event_id = await redis.xadd(
        f"events:{session_id}",
        {
            "type": event_data["type"],
            "data": json.dumps(event_data["data"]),
            "timestamp": str(time.time())
        },
        maxlen=1000
    )
    
    await redis.publish(
        f"events:{session_id}",
        json.dumps({
            "id": event_id,
            "type": event_data["type"],
            "data": event_data["data"]
        })
    )
    
    logger.info(f"✅ Published event: {event_data['type']} for {session_id}")


# ARQ worker configuration
class WorkerSettings:
    """ARQ worker configuration for context generation"""
    
    functions = [context_generation_task]
    
    queue_name = "arq:context"  # Separate queue for context generation
    max_jobs = 10
    job_timeout = 700  # ~11.67 minutes (web scraping can take time)
    keep_result = 3600
    health_check_interval = 60
    handle_signals = True


def get_redis_settings():
    """Get Redis settings from environment"""
    redis_host = os.getenv("REDIS_HOST", "redis")
    redis_port = int(os.getenv("REDIS_PORT", 6379))
    redis_db = int(os.getenv("REDIS_DB", 0))
    redis_password = os.getenv("REDIS_PASSWORD") or None
    
    return RedisSettings(
        host=redis_host,
        port=redis_port,
        database=redis_db,
        password=redis_password
    )


WorkerSettings.redis_settings = get_redis_settings()
