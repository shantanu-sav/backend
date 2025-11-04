"""
ARQ worker for background generation tasks.

This worker executes the existing StreamingService.generate_sse_events()
but writes events to Redis Stream + Pub/Sub instead of yielding directly to client.
"""

import json
import time
import logging
import asyncio
from typing import AsyncGenerator
from arq import cron
from app.core.redis_client import get_redis
from app.services.v1.streaming_service import StreamingService
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import SessionStatus

logger = logging.getLogger(__name__)


async def generate_website_task(
    ctx,
    project_uid: str,
    prompt: str,
    user_id: int,
    model: str,
    project,  # Project model instance (serialized)
    workspace_id: int,
    is_chat: bool = False,
    selected_element: dict = None,
    files: list = None,
    errors: dict = None,
    db=None  # Database session will be recreated in worker
):
    """
    ARQ background task for website generation.
    
    This task:
    1. Calls existing StreamingService.generate_sse_events()
    2. Captures each yielded event
    3. Writes to Redis Stream (persistence)
    4. Publishes to Pub/Sub (real-time fanout)
    5. Updates session progress
    
    Args:
        ctx: ARQ context
        project_uid: Project identifier (also used as session_id)
        prompt: User prompt for generation
        user_id: User ID
        model: AI model to use
        project_uid: Project identifier
        project: Project instance data
        workspace_id: Workspace ID
        is_chat: Chat mode flag
        selected_element: Selected element data
        files: Uploaded files list
        errors: Error context
        db: Database session
    """
    redis = await get_redis()
    token_count = 0
    event_count = 0
    
    # Use project_uid as session_id
    session_id = project_uid
    
    try:
        logger.info(f"🚀 Worker started for session {session_id}")
        
        # Send immediate "generation started" event
        start_event = {
            "type": "generation_started",
            "data": {
                "message": "AI generation started",
                "project_uid": project_uid
            }
        }
        await _publish_event(redis, session_id, start_event)
        
        # Update session status to processing
        await SessionService.update_status(session_id, SessionStatus.PROCESSING)
        
        # Get database session (recreate in worker context)
        from app.models.database import get_db
        db_gen = get_db()
        db = next(db_gen)
        
        try:
            # Create a simple object with project attributes
            # Don't reconstruct Project model - just need .id attribute
            class ProjectProxy:
                def __init__(self, **kwargs):
                    for key, value in kwargs.items():
                        setattr(self, key, value)
            
            if isinstance(project, dict):
                project_obj = ProjectProxy(**project)
            else:
                project_obj = project
            
            # Call existing StreamingService.generate_sse_events()
            event_generator = StreamingService.generate_sse_events(
                prompt=prompt,
                user_id=user_id,
                model=model,
                project_uid=project_uid,
                project=project_obj,
                workspace_id=workspace_id,
                ischat=is_chat,
                selected_element=selected_element,
                db=db,
                files=files or [],
                errors=errors
            )
            
            # Process each event from the generator
            async for sse_event in event_generator:
                # Check stop flag
                if await redis.exists(f"stop:{session_id}"):
                    logger.info(f"⛔ Stop requested for session {session_id}")
                    await SessionService.update_status(session_id, SessionStatus.STOPPED)
                    
                    # Publish stop event
                    stop_event_data = {
                        "type": "stopped",
                        "data": {"message": "Generation stopped by user"}
                    }
                    await _publish_event(redis, session_id, stop_event_data)
                    break
                
                # Parse SSE event
                event_data = _parse_sse_event(sse_event)
                if not event_data:
                    continue
                
                # Write to Redis Stream (persistence)
                event_id = await redis.xadd(
                    f"events:{session_id}",
                    {
                        "type": event_data["type"],
                        "data": json.dumps(event_data["data"]),
                        "timestamp": str(time.time())
                    },
                    maxlen=5000  # Keep last 5000 events
                )
                logger.info(f"✅ Written event to Stream: events:{session_id}, event_id={event_id}, type={event_data['type']}")
                
                # Publish to Pub/Sub (real-time fanout)
                await redis.publish(
                    f"events:{session_id}",
                    json.dumps({
                        "id": event_id,
                        "type": event_data["type"],
                        "data": event_data["data"]
                    })
                )
                
                event_count += 1
                
                # Track tokens for progress
                if event_data["type"] in ["token", "token_batch"]:
                    token_count += event_data["data"].get("count", 1)
                
                # Update progress every 50 events
                if event_count % 50 == 0:
                    progress = min(int((token_count / 2000) * 100), 99)
                    await SessionService.update_progress(
                        session_id,
                        progress,
                        token_count,
                        event_id
                    )
            
            # Mark as completed
            await SessionService.update_status(session_id, SessionStatus.COMPLETED)
            await SessionService.update_progress(session_id, 100, token_count, event_id)
            
            # Publish completion event
            complete_event = {
                "type": "complete",
                "data": {
                    "total_tokens": token_count,
                    "total_events": event_count
                }
            }
            await _publish_event(redis, session_id, complete_event)
            
            logger.info(f"✅ Worker completed for session {session_id}: {token_count} tokens, {event_count} events")
            
            return {
                "success": True,
                "project_uid": project_uid,
                "token_count": token_count,
                "event_count": event_count
            }
            
        finally:
            # Properly close database session and generator
            try:
                db.close()
            finally:
                db_gen.close()
    
    except Exception as e:
        logger.error(f"❌ Worker error for session {session_id}: {e}", exc_info=True)
        
        # Update session with error
        await SessionService.update_status(
            session_id,
            SessionStatus.FAILED,
            error=str(e)
        )
        
        # Publish error event
        error_event = {
            "type": "error",
            "data": {
                "message": f"Generation failed: {str(e)}",
                "error": True
            }
        }
        await _publish_event(redis, session_id, error_event)
        
        return {
            "success": False,
            "project_uid": project_uid,
            "error": str(e)
        }


def _parse_sse_event(sse_line: str) -> dict:
    """
    Parse SSE formatted event into structured data.
    
    SSE format:
        data: {"event": "token", "data": {...}}
    
    Returns:
        {"type": "token", "data": {...}}
    """
    try:
        if not sse_line.startswith("data: "):
            return None
        
        json_str = sse_line[6:].strip()  # Remove "data: " prefix
        if not json_str:
            return None
        
        event_obj = json.loads(json_str)
        
        # Extract event type and data
        event_type = event_obj.get("event", "unknown")
        event_data = event_obj.get("data", {})
        
        return {
            "type": event_type,
            "data": event_data
        }
    except json.JSONDecodeError:
        logger.warning(f"Failed to parse SSE event: {sse_line[:100]}")
        return None
    except Exception as e:
        logger.error(f"Error parsing SSE event: {e}")
        return None


async def _publish_event(redis, session_id: str, event_data: dict):
    """Publish event to both Stream and Pub/Sub"""
    print(f"DEBUG: _publish_event called for session {session_id}, type={event_data['type']}", flush=True)
    logger.info(f"📤 _publish_event called: session_id={session_id}, type={event_data['type']}")
    
    event_id = await redis.xadd(
        f"events:{session_id}",
        {
            "type": event_data["type"],
            "data": json.dumps(event_data["data"]),
            "timestamp": str(time.time())
        }
    )
    print(f"DEBUG: xadd returned event_id={event_id}", flush=True)
    logger.info(f"✅ xadd successful: events:{session_id}, event_id={event_id}")
    
    await redis.publish(
        f"events:{session_id}",
        json.dumps({
            "id": event_id,
            "type": event_data["type"],
            "data": event_data["data"]
        })
    )
    logger.info(f"✅ publish successful: events:{session_id}")


async def cleanup_old_sessions(ctx):
    """
    Cron job to clean up old sessions.
    Runs daily at 2 AM.
    """
    redis = await get_redis()
    
    # This is a placeholder for future implementation
    # You can add logic to clean up sessions older than TTL
    logger.info("🧹 Running session cleanup cron job")


# ARQ worker class for settings
class WorkerSettings:
    """ARQ worker configuration"""
    
    functions = [generate_website_task]
    
    cron_jobs = [
        cron(cleanup_old_sessions, hour=2, minute=0)
    ]
    
    queue_name = "arq:queue"  # Default queue for generation
    max_jobs = 10  # Maximum concurrent jobs per worker
    job_timeout = 600  # 10 minutes timeout per job
    keep_result = 3600  # Keep job results for 1 hour
    
    health_check_interval = 60
    handle_signals = True


# Set redis_settings at module level (will be evaluated when module is imported)
def get_redis_settings():
    """Get Redis settings from environment"""
    import os
    from arq.connections import RedisSettings
    
    redis_host = os.getenv("REDIS_HOST", "redis")
    redis_port = int(os.getenv("REDIS_PORT", "6379"))
    redis_db = int(os.getenv("REDIS_DB", "0"))
    redis_password = os.getenv("REDIS_PASSWORD") or None
    
    logger.info(f"🔧 ARQ Redis Config: host={redis_host}, port={redis_port}, db={redis_db}")
    
    return RedisSettings(
        host=redis_host,
        port=redis_port,
        database=redis_db,
        password=redis_password
    )


# Configure redis_settings
WorkerSettings.redis_settings = get_redis_settings()
