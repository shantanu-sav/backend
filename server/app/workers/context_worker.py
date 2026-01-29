"""
ARQ worker for context generation tasks.

This worker handles business context generation with progress streaming.
Production-ready with comprehensive error handling and fault tolerance.
"""

import json
import time
import logging
import os
import asyncio
from typing import Dict, Any
from arq import cron
from arq.connections import RedisSettings
from app.core.redis_client import get_redis, redis_client
from app.core.redis_handlers import StreamHandler, PubSubHandler
from app.services.v1.context_service import context_service
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import SessionStatus, CheckpointStatus
from app.models.database import get_db
from app.services.v1.chat_history_service import ChatHistoryService
from app.services.v1.job_service import JobService
from app.models.job import JobType
from app.core.config import settings
from app.core.redis_client import parse_redis_url
from app.core.logging_config import setup_logging, correlation_id_var, session_id_var, project_uid_var

logger = logging.getLogger(__name__)
# Initialize logging for worker process (before logger = logging.getLogger)
setup_logging(
    log_level=settings.log_level,
    log_dir=settings.log_path,
    dev_mode=(settings.environment.lower() == "development")
)
# Production configuration
REDIS_OPERATION_TIMEOUT = 5.0  # Timeout for Redis operations in seconds
# Stop check configuration (optional - requires frontend stop button)
ENABLE_STOP_CHECK = True  # Set to False if no stop button in UI
STOP_CHECK_INTERVAL = 3  # Check stop flag every N events (reduces Redis load)


async def context_generation_task(
    ctx,
    project_uid: str,
    prompt: str,
    user_id: int,
    project_id: int,
    workspace_id: int,
    isqa: bool = False,
    questions: str = None,
    request_id: str = None,  # Request ID from API (for correlation)
    api_session_id: str = None  # Session ID from API (for tracking)
) -> Dict[str, Any]:
    """
    ARQ background task for context generation.
    Production-ready with comprehensive error handling and fault tolerance.
    
    ============================================================================
    HOW THIS WORKER WORKS (Step-by-Step Flow):
    ============================================================================
    
    1. Initialize: Set up Redis connection, handlers, and tracking variables
    2. Publish Start: Send "context_started" event to client
    3. Update Status: Mark session as PROCESSING in Redis
    4. Main Loop: Process events from context service:
       - web_search_complete → Web search finished
       - scraping_complete → Website scraping finished
       - questions_complete → AI questions generated (with questions data)
       - context_complete → Final event, everything done
    5. Stop Check (optional): If enabled, check Redis stop flag every 3 events
    6. Publish Events: Send each event to Redis Stream (persistent) + Pub/Sub (real-time)
    7. Track Status: Monitor for completion/error events (don't break early!)
    8. Finalize: Update session to COMPLETED or FAILED based on results
    9. Return Metrics: Send back success status, event counts, duration
    10. Cleanup: Always close Redis connection to prevent leaks
    
    ============================================================================
    REFRESH vs STOP (Important Difference!):
    ============================================================================
    
    User Refresh/Disconnect:
    - Worker continues running in background (this is good!)
    - Events stored in Redis Stream (persistent)
    - When user reconnects, frontend replays events from stream
    - User sees progress update to current state
    - No action needed - streaming architecture handles this
    
    User Clicks Stop Button:
    - Worker checks Redis stop flag (if ENABLE_STOP_CHECK=True)
    - Worker breaks loop and stops job immediately
    - Session updated to STOPPED
    - Requires stop button in frontend + API endpoint to set stop flag
    
    ============================================================================
    WHY TIMEOUT PROTECTION?
    ============================================================================
    Every Redis operation wrapped in asyncio.wait_for(timeout=5s) because:
    - Redis can be slow (network issues, high load)
    - Without timeout: Worker hangs forever, blocks other jobs
    - With timeout: Worker continues after 5 seconds, doesn't block queue
    - Context jobs take 2-7 minutes, so 5s timeout gives enough buffer
    
    ============================================================================
    WHY TRY/EXCEPT ON EVERYTHING?
    ============================================================================
    Each operation has try/except because:
    - One failed publish shouldn't crash entire job
    - Worker continues processing even if individual operations fail
    - Tracks failed operations in metrics for debugging
    
    ============================================================================
    
    Events yielded:
    - context_started: Job started
    - web_search_complete: Web search finished
    - scraping_complete: Web scraping finished
    - questions_complete: AI questions generated (with data)
    - context_complete: Full context done
    - stopped: User clicked stop button (if enabled)
    - error: Failure occurred
    
    Returns:
        Dict with success status, metrics, and optional error
    """
    # ============================================================================
    # SET CONTEXT VARIABLES FOR LOGGING
    # ============================================================================
    # These context variables allow logs in this worker to include request_id,
    # session_id, and project_uid making it possible to correlate worker logs with API logs
    if request_id:
        correlation_id_var.set(request_id)
    
    if api_session_id:
        session_id_var.set(api_session_id)
    
    # Set project_uid for all logs in this worker
    project_uid_var.set(project_uid)
    
    # ============================================================================
    # STEP 1: Initialize variables and tracking
    # ============================================================================
    session_id = f"context_{project_uid}"  # Unique session ID for this job
    redis = None  # Will hold Redis connection (initialized later)
    start_time = time.time()  # Track job duration
    job_id = None  # Will hold database job ID for tracking
    db = None  # Database session for job tracking
    
    # Metrics tracking (for monitoring and debugging)
    event_count = 0  # Total events processed
    published_events = 0  # Successfully published events
    failed_publishes = 0  # Failed publish attempts
    
    # Ensure Redis connection is healthy before starting work
    if not await redis_client.ensure_connection():
        logger.error(f"❌ Redis unavailable for context worker {project_uid}")
        raise RuntimeError("Redis connection unavailable - cannot start worker")
    
    # Initialize Redis handlers for streaming and pub/sub
    stream_handler = StreamHandler(redis_client)  # For Redis Streams (persistent)
    pubsub_handler = PubSubHandler(redis_client)  # For Redis Pub/Sub (real-time)
    
    try:
        # ============================================================================
        # STEP 1A: Create job record in database for tracking
        # ============================================================================
        try:
            db = next(get_db())
            job = JobService.create_job(
                db=db,
                job_type=JobType.CONTEXT,
                job_name=f"Context: {project_uid}",
                description=f"Context generation for project {project_uid}",
                user_id=user_id,
                workspace_id=workspace_id,
                project_id=project_id,
                input_data={
                    "project_uid": project_uid,
                    "prompt": prompt[:200] if prompt else None,  # Store truncated prompt
                    "isqa": isqa
                }
            )
            job_id = job.id
            logger.info(f"📝 Job record created: {job_id}")
        except Exception as e:
            logger.warning(f"⚠️  Failed to create job record: {e}")
            # Continue without job tracking if it fails
        
        # ============================================================================
        # STEP 2: Get Redis connection and validate
        # ============================================================================
        redis = await get_redis()
        if not redis:
            raise RuntimeError("Failed to get Redis connection")
        
        logger.info(f"🚀 Context worker started | project={project_uid} | user={user_id} | isqa={isqa}")
        
        # ============================================================================
        # STEP 2A: Mark job as running
        # ============================================================================
        if job_id and db:
            try:
                JobService.start_job(db, job_id)
            except Exception as e:
                logger.warning(f"⚠️  Failed to start job: {e}")
        
        # ============================================================================
        # STEP 3: Publish job start event (with timeout protection)
        # ============================================================================
        # Try to publish start event, but don't fail if it doesn't work
        try:
            await asyncio.wait_for(
                pubsub_handler.publish_to_stream_and_pubsub(
                    session_id=session_id,
                    event_type="context_started",
                    event_data={"message": "Context generation started", "project_uid": project_uid},
                    stream_handler=stream_handler,
                    maxlen=1000
                ),
                timeout=REDIS_OPERATION_TIMEOUT  # Max 5 seconds, then timeout
            )
            published_events += 1
        except Exception as e:
            logger.warning(f"⚠️ Failed to publish start event: {e}")
            failed_publishes += 1
            # Continue anyway - start event not critical
        
        # ============================================================================
        # STEP 4: Update session status to PROCESSING (with timeout)
        # ============================================================================
        try:
            await asyncio.wait_for(
                SessionService.update_status(session_id, SessionStatus.PROCESSING),
                timeout=REDIS_OPERATION_TIMEOUT
            )
        except Exception as e:
            logger.warning(f"⚠️ Failed to update session status: {e}")
            # Continue anyway
        
        # ============================================================================
        # STEP 5: Initialize completion tracking flags
        # ============================================================================
        completed_successfully = False  # True when context_complete event received
        has_error = False  # True when error event received
        stop_requested = False  # True when user clicks stop (if enabled)
        
        # ============================================================================
        # STEP 6: Main event processing loop
        # Process events from context service (web search, scraping, questions, etc.)
        # Note: User refresh/disconnect is handled by stream replay - don't stop worker!
        # ============================================================================
        # Start first checkpoint
        if job_id and db:
            try:
                JobService.start_checkpoint(db, job_id, "web_search")
            except Exception as e:
                logger.warning(f"⚠️  Failed to start checkpoint: {e}")
        
        async for event_data in context_service.generate_business_context(
            user_prompt=prompt,
            project_uid=project_uid,
            project_id=project_id,
            user_id=user_id,
            workspace_id=workspace_id,
            isqa=isqa,
            questions=questions,
            db=db  # Pass database session for AI call logging
        ):
            event_count += 1  # Track how many events we've processed
            
            # ------------------------------------------------------------------------
            # STEP 6A: Check if user clicked "Stop" button (optional, if enabled)
            # Note: This is different from refresh/disconnect!
            # - Refresh/disconnect: Worker continues, user sees progress on reconnect
            # - Stop button: Worker actually stops the job
            # ------------------------------------------------------------------------
            if ENABLE_STOP_CHECK and event_count % STOP_CHECK_INTERVAL == 0:
                try:
                    # Check if stop flag exists in Redis (with timeout protection)
                    stop_exists = await asyncio.wait_for(
                        redis.exists(f"stop:{session_id}"),
                        timeout=REDIS_OPERATION_TIMEOUT
                    )
                    
                    if stop_exists:
                        logger.info(f"⛔ Stop requested for {session_id} after {event_count} events")
                        stop_requested = True
                        
                        # Update session status to STOPPED
                        try:
                            await asyncio.wait_for(
                                SessionService.update_status(session_id, SessionStatus.STOPPED),
                                timeout=REDIS_OPERATION_TIMEOUT
                            )
                        except Exception as e:
                            logger.warning(f"⚠️ Failed to update stop status: {e}")
                        
                        # Publish stop event so client knows job was stopped
                        try:
                            await asyncio.wait_for(
                                pubsub_handler.publish_to_stream_and_pubsub(
                                    session_id=session_id,
                                    event_type="stopped",
                                    event_data={"message": "Context generation stopped by user"},
                                    stream_handler=stream_handler,
                                    maxlen=1000
                                ),
                                timeout=REDIS_OPERATION_TIMEOUT
                            )
                            published_events += 1
                        except Exception as e:
                            logger.warning(f"⚠️ Failed to publish stop event: {e}")
                            failed_publishes += 1
                        
                        break  # Exit the loop - job is stopped
                        
                except asyncio.TimeoutError:
                    # Stop check took too long (Redis slow), skip this time
                    logger.warning(f"⏱️ Stop check timeout at event {event_count}")
                except Exception as e:
                    # Stop check failed for some reason, continue processing
                    logger.warning(f"⚠️ Stop check failed: {e}")
            
            # ------------------------------------------------------------------------
            # STEP 6B: Publish event to Redis Stream + Pub/Sub (with timeout)
            # Stream = persistent (can replay after refresh), Pub/Sub = real-time
            # ------------------------------------------------------------------------
            try:
                await asyncio.wait_for(
                    pubsub_handler.publish_to_stream_and_pubsub(
                        session_id=session_id,
                        event_type=event_data["type"],  # e.g., "web_search_complete"
                        event_data=event_data["data"],  # Actual event data
                        stream_handler=stream_handler,
                        maxlen=1000  # Keep last 1000 events in stream
                    ),
                    timeout=REDIS_OPERATION_TIMEOUT
                )
                published_events += 1  # Success!
            except asyncio.TimeoutError:
                # Publishing took too long (Redis slow)
                logger.warning(f"⏱️ Event publish timeout: {event_data['type']}")
                failed_publishes += 1
                # Continue processing - don't crash on one failed publish
            except Exception as e:
                # Publishing failed for some other reason
                logger.warning(f"⚠️ Failed to publish event {event_data['type']}: {e}")
                failed_publishes += 1
                # Continue processing
            
            # ------------------------------------------------------------------------
            # STEP 6C: Track completion status based on event type
            # Don't break early - let generator finish naturally to ensure all events
            # are published (especially important for questions_complete event)
            # ------------------------------------------------------------------------
            event_type = event_data["type"]
            
            # Update checkpoints for major events
            if event_type == "web_search_complete":
                try:
                    await asyncio.wait_for(
                        SessionService.update_checkpoint(
                            project_uid=project_uid,
                            checkpoint_name="web_search",
                            status=CheckpointStatus.COMPLETED,
                            db_ref={"table": "context_history", "project_id": project_id},
                            job_type="context"
                        ),
                        timeout=REDIS_OPERATION_TIMEOUT
                    )
                    logger.info(f"✅ Checkpoint updated: web_search completed")
                    
                    # Update job checkpoint and start next one
                    if job_id and db:
                        try:
                            JobService.complete_checkpoint(db, job_id, {"event": "web_search_complete"})
                            JobService.start_checkpoint(db, job_id, "scraping")
                        except Exception as e:
                            logger.warning(f"⚠️  Failed to update job checkpoint: {e}")
                except Exception as e:
                    logger.warning(f"⚠️ Failed to update web_search checkpoint: {e}")
            
            elif event_type == "scraping_complete":
                try:
                    await asyncio.wait_for(
                        SessionService.update_checkpoint(
                            project_uid=project_uid,
                            checkpoint_name="scraping",
                            status=CheckpointStatus.COMPLETED,
                            db_ref={"table": "context_history", "project_id": project_id},
                            job_type="context"
                        ),
                        timeout=REDIS_OPERATION_TIMEOUT
                    )
                    logger.info(f"✅ Checkpoint updated: scraping completed")
                    
                    # Update job checkpoint and start next one
                    if job_id and db:
                        try:
                            JobService.complete_checkpoint(db, job_id, {"event": "scraping_complete"})
                            JobService.start_checkpoint(db, job_id, "questions")
                        except Exception as e:
                            logger.warning(f"⚠️  Failed to update job checkpoint: {e}")
                except Exception as e:
                    logger.warning(f"⚠️ Failed to update scraping checkpoint: {e}")
            
            elif event_type == "questions_complete":
                questions = event_data.get("data", {}).get("questions", [])
                
                # CRITICAL: Save questions to DB
                if questions:
                    await ChatHistoryService.save_questions_to_chat_history(
                        project_id=project_id,
                        user_id=user_id,
                        workspace_id=workspace_id,
                        questions=questions
                    )
                    logger.info(f"✅ Questions saved")
                
                # NON-CRITICAL: Update checkpoint (don't fail if this errors)
                try:
                    await asyncio.wait_for(
                        SessionService.update_checkpoint(
                            project_uid=project_uid,
                            checkpoint_name="questions",
                            status=CheckpointStatus.COMPLETED,
                            db_ref={"table": "context_history", "project_id": project_id},
                            job_type="context"
                        ),
                        timeout=REDIS_OPERATION_TIMEOUT
                    )
                    logger.info(f"✅ Checkpoint updated")
                except Exception as e:
                    logger.warning(f"⚠️ Checkpoint update failed (non-critical): {e}")
                
                # Update job checkpoint
                if job_id and db:
                    try:
                        JobService.complete_checkpoint(db, job_id, {"event": "questions_complete", "question_count": len(questions)})
                    except Exception as e:
                        logger.warning(f"⚠️ Job checkpoint failed: {e}")
            
            if event_type == "context_complete":
                # This is the final event - context generation is done!
                completed_successfully = True
                logger.info(f"🏁 Context generation completed | events={event_count} | published={published_events}")
            elif event_type == "error":
                # An error occurred during generation
                has_error = True
                logger.error(f"❌ Context generation error event received")
        
        # ============================================================================
        # STEP 7: Update final session status based on what happened
        # Only update if job wasn't stopped by user
        # ============================================================================
        if not stop_requested:
            # Determine final status: FAILED if error, otherwise COMPLETED
            final_status = SessionStatus.FAILED if has_error else SessionStatus.COMPLETED
            
            try:
                await asyncio.wait_for(
                    SessionService.update_status(
                        session_id,
                        final_status,
                        error="Context generation failed" if has_error else None
                    ),
                    timeout=REDIS_OPERATION_TIMEOUT
                )
            except Exception as e:
                logger.error(f"❌ Failed to update final session status: {e}")
            
            # Log completion with metrics
            duration = time.time() - start_time
            
            # Update job status
            if job_id and db:
                try:
                    if has_error:
                        JobService.fail_job(db, job_id, "Context generation failed")
                    elif completed_successfully:
                        JobService.complete_job(db, job_id, {
                            "events_processed": event_count,
                            "events_published": published_events,
                            "duration_seconds": round(duration, 2)
                        })
                except Exception as e:
                    logger.warning(f"⚠️  Failed to update job status: {e}")
            
            if has_error:
                logger.info(f"❌ Context worker FAILED | project={project_uid} | duration={duration:.2f}s")
            elif completed_successfully:
                logger.info(f"✅ Context worker COMPLETED | project={project_uid} | duration={duration:.2f}s | events={event_count}")
            else:
                # Finished but no explicit completion event (shouldn't happen normally)
                logger.warning(f"⚠️ Context worker finished without completion event | project={project_uid}")
        else:
            # Job was stopped - calculate duration for stopped case
            duration = time.time() - start_time
            
            # Update job as cancelled
            if job_id and db:
                try:
                    JobService.cancel_job(db, job_id)
                except Exception as e:
                    logger.warning(f"⚠️  Failed to cancel job: {e}")
        
        # ============================================================================
        # STEP 8: Return success result with metrics
        # ============================================================================
        return {
            "success": completed_successfully and not has_error and not stop_requested,
            "project_uid": project_uid,
            "events_processed": event_count,
            "events_published": published_events,
            "failed_publishes": failed_publishes,
            "duration_seconds": round(duration, 2),
            "stopped": stop_requested,
            "completed": completed_successfully
        }
        
    # ============================================================================
    # STEP 9: Handle asyncio cancellation (worker killed by ARQ)
    # ============================================================================
    except asyncio.CancelledError:
        # Worker was cancelled (timeout or manual kill)
        duration = time.time() - start_time
        logger.warning(f"⚠️ Context worker cancelled | project={project_uid} | duration={duration:.2f}s")
        
        # Try to update session status (best effort)
        try:
            await SessionService.update_status(session_id, SessionStatus.STOPPED)
        except Exception:
            pass  # Ignore errors during cleanup
        
        # Cancel job
        if job_id and db:
            try:
                JobService.cancel_job(db, job_id)
            except Exception:
                pass
        
        return {
            "success": False,
            "project_uid": project_uid,
            "error": "Worker cancelled",
            "cancelled": True,
            "duration_seconds": round(duration, 2)
        }
        
    # ============================================================================
    # STEP 10: Handle any unexpected errors (top-level exception handler)
    # ============================================================================
    except Exception as e:
        # Something unexpected went wrong
        duration = time.time() - start_time
        logger.error(f"❌ Context worker FATAL ERROR | project={project_uid} | error={str(e)} | duration={duration:.2f}s", exc_info=True)
        
        # Try to update session status to FAILED (best effort)
        try:
            await asyncio.wait_for(
                SessionService.update_status(session_id, SessionStatus.FAILED, error=str(e)),
                timeout=REDIS_OPERATION_TIMEOUT
            )
        except Exception as status_error:
            logger.error(f"❌ Failed to update error status: {status_error}")
        
        # Fail job
        if job_id and db:
            try:
                JobService.fail_job(db, job_id, str(e))
            except Exception:
                pass
        
        # Try to publish error event so client knows what happened (best effort)
        try:
            await asyncio.wait_for(
                pubsub_handler.publish_to_stream_and_pubsub(
                    session_id=session_id,
                    event_type="error",
                    event_data={"message": f"Context generation failed: {str(e)}", "error": True, "fatal": True},
                    stream_handler=stream_handler,
                    maxlen=1000
                ),
                timeout=REDIS_OPERATION_TIMEOUT
            )
        except Exception as publish_error:
            logger.error(f"❌ Failed to publish error event: {publish_error}")
        
        return {
            "success": False,
            "project_uid": project_uid,
            "error": str(e),
            "fatal": True,
            "duration_seconds": round(duration, 2)
        }
    
    # ============================================================================
    # STEP 11: Cleanup - Always close Redis connection
    # This prevents connection leaks that could exhaust Redis connection pool
    # ============================================================================
    finally:
        if redis:
            try:
                await redis.close()
            except Exception as e:
                logger.warning(f"⚠️ Failed to close Redis connection: {e}")


# ARQ worker configuration
class WorkerSettings:
    """ARQ worker configuration for context generation"""
    
    functions = [context_generation_task]
    
    queue_name = "arq:context"  # Separate queue for context generation
    max_jobs = 20  # Increased from 10 to allow more concurrent jobs
    job_timeout = 700  # ~11.67 minutes (web scraping can take time)
    keep_result = 3600
    health_check_interval = 60
    handle_signals = True


def get_redis_settings():
    """Get Redis settings from environment"""    
    # Parse REDIS_URL
    redis_config = parse_redis_url(settings.redis_url)
    
    logger.info(f"🔧 ARQ Redis Config: host={redis_config['host']}, port={redis_config['port']},db={redis_config['database']}")
    
    return RedisSettings(**redis_config)


WorkerSettings.redis_settings = get_redis_settings()
