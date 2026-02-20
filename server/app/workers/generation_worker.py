"""
ARQ worker for background generation tasks.

This worker executes the existing StreamingService.generate_sse_events()
but writes events to Redis Stream + Pub/Sub instead of yielding directly to client.
"""

import json
import logging
import asyncio
from concurrent.futures import ThreadPoolExecutor
from arq import cron
from app.core.redis_client import get_redis, redis_client
from app.core.redis_handlers import StreamHandler, PubSubHandler
from app.services.v1.streaming_service import StreamingService
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import SessionStatus, CheckpointStatus
from app.utils.resume_helper import resume_from_checkpoint
from app.services.v1.streaming_operations import streaming_operations
from app.services.v1.job_service import JobService
from app.models.job import JobType
from arq.connections import RedisSettings
from app.core.config import settings
from app.core.redis_client import parse_redis_url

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
    ARQ background task for website generation with crash recovery.
    
    ============================================================================
    CRASH RECOVERY ARCHITECTURE
    ============================================================================
    
    This worker supports automatic crash recovery via checkpoint resume:
    
    1. DETECTION (Router):
       - User reconnects with same project_uid
       - Router detects session status = FAILED or stale PROCESSING
       - Router calls can_resume(project_uid, "generation")
       - If resumable, router enqueues NEW worker job
    
    2. WORKER STARTUP (This function):
       - Worker checks: resume_from_checkpoint(project_uid, "generation")
       - If resuming:
         * Loads skip_checkpoints (already completed)
         * Attempts to recover state from disk
         * Logs resume context
    
    3. CHECKPOINT EXECUTION (StreamingService):
       - execute_checkpoint_with_retry() handles each checkpoint
       - If checkpoint already COMPLETED → skip
       - If checkpoint FAILED → retry with exponential backoff
       - If checkpoint new → execute normally
    
    4. STATE RECOVERY:
       - file_saved: Recovers files from disk via project.json manifest
       - git_commit: Uses existing Git repo, validates .git/ exists
       - deployment: Checks GitHub repo exists, resumes from there
    
    EXAMPLE CRASH SCENARIO:
    
    Initial Run:
      ✅ ai_generation: COMPLETED
      ✅ file_saved: COMPLETED  
      ⚠️ git_commit: PROCESSING (worker crashes here)
      ⏸️ deployment: NOT STARTED
    
    Resume Flow:
      1. Router detects: PROCESSING for 60+ seconds (stale)
      2. Router calls: can_resume() → resume_from = "file_saved"
      3. New worker starts:
         - skip_checkpoints = ["ai_generation", "file_saved"]
         - recovered_state = {files, project_path, saved_files}
      4. StreamingService:
         - Skips ai_generation ✓
         - Skips file_saved ✓ (files already on disk)
         - Retries git_commit (uses recovered project_path)
         - Continues deployment
    
    ============================================================================
    
    This task:
    1. Detects crash recovery and loads checkpoint state
    2. Calls StreamingService.generate_sse_events() with recovered context
    3. Captures each yielded event
    4. Writes to Redis Stream (persistence)
    5. Publishes to Pub/Sub (real-time fanout)
    6. Updates session progress
    
    Args:
        ctx: ARQ context
        project_uid: Project identifier (also used as session_id)
        prompt: User prompt for generation
        user_id: User ID
        model: AI model to use
        project: Project instance data
        workspace_id: Workspace ID
        is_chat: Chat mode flag
        selected_element: Selected element data
        files: Uploaded files list
        errors: Error context
        db: Database session
    """
    # Ensure Redis connection is healthy before starting work
    if not await redis_client.ensure_connection():
        logger.error(f"❌ Redis unavailable for worker session {project_uid}")
        raise RuntimeError("Redis connection unavailable - cannot start worker")
    
    redis = await get_redis()
    token_count = 0
    event_count = 0
    project_generated = False  # Track if files were generated
    files_count = 0  # Track number of files saved
    job_id = None  # Track job ID for database
    db_job = None  # Database session for job tracking
    deployment_failed = False  # Track if deployment failed
    worker_broke_early = False  # Track if loop broke early (error/stop)
    
    # Use prefixed session_id for stream (matches context pattern)
    session_id = f"generation_{project_uid}"
    
    # Initialize handlers
    stream_handler = StreamHandler(redis_client)
    pubsub_handler = PubSubHandler(redis_client)
    
    try:
        logger.info(f"🚀 Worker started for session {session_id}")
        
        # ============================================================================
        # Create job record in database
        # ============================================================================
        try:
            from app.models.database import get_db
            db_gen = get_db()
            db_job = next(db_gen)
            
            # Get project_id
            project_id = project["id"] if isinstance(project, dict) else project.id
            
            job = JobService.create_job(
                db=db_job,
                job_type=JobType.GENERATION,
                job_name=f"Generation: {project_uid}",
                description=f"Website generation for project {project_uid}",
                user_id=user_id,
                workspace_id=workspace_id,
                project_id=project_id,
                input_data={
                    "project_uid": project_uid,
                    "prompt": prompt[:200] if prompt else None,
                    "model": model,
                    "is_chat": is_chat
                }
            )
            job_id = job.id
            logger.info(f"📝 Job record created: {job_id}")
        except Exception as e:
            logger.warning(f"⚠️  Failed to create job record: {e}")
        
        # ============================================================================
        # CRASH RECOVERY: Check if resuming from previous worker crash
        # ============================================================================
        resume_info = await resume_from_checkpoint(
            project_uid=project_uid,
            project_id=project["id"] if isinstance(project, dict) else project.id,
            user_id=user_id,
            workspace_id=workspace_id,
            job_type="generation"
        )
        
        is_resuming = resume_info.get("should_resume", False)
        resume_from = resume_info.get("resume_from_checkpoint", None)
        skip_checkpoints = resume_info.get("skip_checkpoints", [])
        recovered_state = None
        
        if is_resuming:
            logger.info(f"🔄 CRASH RECOVERY: Resuming from checkpoint '{resume_from}'")
            logger.info(f"⏭️ Skipping completed checkpoints: {skip_checkpoints}")
            
            # Attempt to recover generation state from disk
            try:
                recovered_state = await streaming_operations.recover_generation_state(project_uid)
                
                if recovered_state:
                    logger.info(f"✅ Recovered state: {recovered_state['file_count']} files from {recovered_state['project_path']}")
                else:
                    logger.warning(f"⚠️ No state to recover - will regenerate from checkpoint '{resume_from}'")
                    
            except Exception as recovery_err:
                logger.error(f"❌ State recovery failed: {recovery_err}")
                # Continue without recovered state - will retry checkpoint
        else:
            logger.info(f"🆕 Starting fresh generation (not a crash recovery)")
            
            # Clear old checkpoints from Redis for fresh generation (update request)
            # This prevents showing old completed checkpoints from previous generation
            try:
                await SessionService.clear_checkpoints(project_uid)
                logger.info(f"🧹 Cleared old checkpoints for fresh generation: {project_uid}")
            except Exception as clear_err:
                logger.warning(f"⚠️ Failed to clear old checkpoints: {clear_err}")
        
        # Send immediate "generation started" event
        await pubsub_handler.publish_to_stream_and_pubsub(
            session_id=session_id,
            event_type="generation_started",
            event_data={
                "message": "AI generation started" if not is_resuming else f"Resuming from {resume_from}",
                "project_uid": project_uid,
                "is_resuming": is_resuming,
                "resume_from": resume_from
            },
            stream_handler=stream_handler,
            maxlen=5000
        )
        
        # Update session status to processing (use project_uid for session metadata)
        await SessionService.update_status(project_uid, SessionStatus.PROCESSING)
        
        # Mark job as running
        if job_id and db_job:
            try:
                JobService.start_job(db_job, job_id)
                # Start first checkpoint
                if not is_chat:
                    JobService.start_checkpoint(db_job, job_id, "ai_generation")
            except Exception as e:
                logger.warning(f"⚠️  Failed to start job: {e}")
        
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
            
            # Set initial checkpoint for ai_generation if not in chat mode
            # Skip if resuming and ai_generation already completed
            if not is_chat:
                if is_resuming and "ai_generation" in skip_checkpoints:
                    logger.info(f"⏭️ Skipping ai_generation checkpoint (already completed)")
                    # Keep checkpoint as COMPLETED, don't reset to PROCESSING
                else:
                    try:
                        await SessionService.update_checkpoint(
                            project_uid=project_uid,
                            checkpoint_name="ai_generation",
                            status=CheckpointStatus.PROCESSING,
                            message="AI is generating code...",
                            job_type="generation"
                        )
                        logger.info(f"📍 Checkpoint: ai_generation -> PROCESSING")
                    except Exception as checkpoint_err:
                        logger.error(f"❌ Failed to set initial checkpoint: {checkpoint_err}")
            
            # Process each event from the generator
            async for sse_event in event_generator:
                # Check stop flag (stop key uses project_uid)
                if await redis.exists(f"stop:{project_uid}"):
                    logger.info(f"⛔ Stop requested for session {session_id}")
                    await SessionService.update_status(project_uid, SessionStatus.STOPPED)
                    
                    # Cancel job
                    if job_id and db_job:
                        try:
                            JobService.cancel_job(db_job, job_id)
                            logger.info(f"🚫 Job {job_id} cancelled")
                        except Exception as e:
                            logger.warning(f"⚠️  Failed to cancel job: {e}")
                    
                    # Publish stop event
                    await pubsub_handler.publish_to_stream_and_pubsub(
                        session_id=session_id,
                        event_type="stopped",
                        event_data={"message": "Generation stopped by user"},
                        stream_handler=stream_handler,
                        maxlen=5000
                    )
                    worker_broke_early = True
                    break
                
                # Parse SSE event
                event_data = _parse_sse_event(sse_event)
                if not event_data:
                    continue
                
                # Write to Redis Stream + Pub/Sub
                event_id, _ = await pubsub_handler.publish_to_stream_and_pubsub(
                    session_id=session_id,
                    event_type=event_data["type"],
                    event_data=event_data["data"],
                    stream_handler=stream_handler,
                    maxlen=5000
                )
                
                event_count += 1
                
                # Track if project files were generated (completion event)
                if event_data["type"] == "completion" and not is_chat:
                    completion_data = event_data.get("data", {})
                    files_count = completion_data.get("files_saved", 0)
                    if files_count > 0:
                        project_generated = True
                        logger.info(f"📦 Project generated with {files_count} files")
                        
                        # Complete ai_generation checkpoint
                        if job_id and db_job:
                            try:
                                JobService.complete_checkpoint(db_job, job_id, "ai_generation")
                                JobService.start_checkpoint(db_job, job_id, "file_saved")
                            except Exception as e:
                                logger.warning(f"⚠️  Failed to update checkpoint: {e}")
                
                # Mark stream as done when final "done" event is received
                if event_data["type"] == "done" and project_generated and not is_chat:
                    logger.info(f"🏁 Stream done for {project_uid}")
                    
                    # Update session status based on whether deployment failed
                    try:
                        if deployment_failed:
                            # Deployment failed - set status to FAILED
                            await SessionService.update_status(
                                project_uid, 
                                SessionStatus.FAILED,
                                error="Deployment failed - see error logs"
                            )
                            await SessionService.update_progress(project_uid, 100, 0, "final")
                            logger.info(f"❌ Session {project_uid} status updated to FAILED (deployment failed)")
                        else:
                            # No failures - mark as COMPLETED
                            await SessionService.update_status(project_uid, SessionStatus.COMPLETED)
                            await SessionService.update_progress(project_uid, 100, 0, "final")
                            logger.info(f"✅ Session {project_uid} status updated to COMPLETED")
                    except Exception as status_err:
                        logger.error(f"❌ Failed to update session status: {status_err}")
                    
                    # Complete job checkpoints (only mark deployment as complete if it didn't fail)
                    if job_id and db_job:
                        try:
                            JobService.complete_checkpoint(db_job, job_id, "file_saved")
                            JobService.start_checkpoint(db_job, job_id, "git_commit")
                            JobService.complete_checkpoint(db_job, job_id, "git_commit")
                            JobService.start_checkpoint(db_job, job_id, "deployment")
                            
                            # Only complete deployment checkpoint if it didn't fail
                            if not deployment_failed:
                                JobService.complete_checkpoint(db_job, job_id, "deployment")
                                logger.info(f"✅ All checkpoints completed for job {job_id}")
                            else:
                                logger.info(f"⚠️  Deployment checkpoint not completed (failed) for job {job_id}")
                        except Exception as e:
                            logger.warning(f"⚠️  Failed to update checkpoints: {e}")
                
                # Handle deployment_failed event (Vercel/deployment failures)
                if event_data["type"] == "deployment_failed" and not is_chat:
                    error_logs = event_data.get("data", {}).get("error_logs", "Unknown deployment error")
                    logger.error(f"❌ Deployment failed event received for {project_uid}: {error_logs}")
                    
                    # Set flag to prevent "done" handler from marking as COMPLETED
                    deployment_failed = True
                    
                    # Mark deployment checkpoint as failed
                    if job_id and db_job:
                        try:
                            JobService.fail_checkpoint(db_job, job_id, "deployment", error_logs)
                            logger.info(f"❌ Deployment checkpoint marked as failed for job {job_id}")
                        except Exception as job_err:
                            logger.warning(f"⚠️  Failed to update deployment checkpoint: {job_err}")
                    
                    # Note: Session status will be set to FAILED in "done" handler
                    # This avoids race condition and ensures single source of truth
                
                # Handle error event (Git/deploy failures after retries)
                if event_data["type"] == "error" and not is_chat:
                    error_message = event_data.get("data", {}).get("content", "Unknown error")
                    logger.error(f"❌ Error event received for {project_uid}: {error_message}")
                    
                    # Update session status to FAILED
                    try:
                        await SessionService.update_status(project_uid, SessionStatus.FAILED, error=error_message)
                        logger.info(f"❌ Session {project_uid} status updated to FAILED")
                    except Exception as status_err:
                        logger.error(f"❌ Failed to update session status: {status_err}")
                    
                    # Mark job as failed
                    if job_id and db_job:
                        try:
                            JobService.fail_job(db_job, job_id, error_message)
                            logger.info(f"❌ Job {job_id} marked as failed")
                        except Exception as job_err:
                            logger.warning(f"⚠️  Failed to update job status: {job_err}")
                    
                    # Break out of event loop on error
                    worker_broke_early = True
                    break
                
                # No need to update checkpoints here - they're now updated in StreamingService
                # when events are yielded (ai_generation, file_saved)
                # git_commit and deployment are also updated by StreamingService during operations
                
                # Track tokens for progress
                if event_data["type"] in ["token", "token_batch"]:
                    token_count += event_data["data"].get("count", 1)
                
                # Update progress every 50 events
                if event_count % 50 == 0:
                    progress = min(int((token_count / 2000) * 100), 99)
                    await SessionService.update_progress(
                        project_uid,
                        progress,
                        token_count,
                        event_id
                    )
            
            # Session status is already updated to COMPLETED when "done" event is received
            # Note: Git operations are handled by StreamingService after file generation
            # git_commit and deployment checkpoints are updated by StreamingService
            # during the actual Git and GitHub operations
            
            # Only publish "complete" if the generator finished cleanly.
            # If the loop broke early (error/stop), a terminal event was already
            # published — publishing "complete" on top would mislead the frontend.
            if not worker_broke_early:
                await pubsub_handler.publish_to_stream_and_pubsub(
                    session_id=session_id,
                    event_type="complete",
                    event_data={
                        "message": "Generation flow complete",
                        "total_tokens": token_count,
                        "total_events": event_count
                    },
                    stream_handler=stream_handler,
                    maxlen=5000
                )
                logger.info(f"✅ Worker completed for session {session_id}: {token_count} tokens, {event_count} events")
            else:
                logger.info(f"⚠️ Worker exited early for session {session_id} — skipping 'complete' event (error/stop already published)")
            
            # Mark job as complete
            if job_id and db_job:
                try:
                    output_data = {
                        "project_uid": project_uid,
                        "token_count": token_count,
                        "event_count": event_count,
                        "project_generated": project_generated
                    }
                    JobService.complete_job(db_job, job_id, output_data)
                    logger.info(f"✅ Job {job_id} marked as completed")
                except Exception as e:
                    logger.warning(f"⚠️  Failed to complete job: {e}")
            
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
        
        # Fail job
        if job_id and db_job:
            try:
                JobService.fail_job(db_job, job_id, str(e))
                logger.info(f"❌ Job {job_id} marked as failed")
            except Exception as job_err:
                logger.warning(f"⚠️  Failed to update job status: {job_err}")
        
        # Update session with error
        await SessionService.update_status(
            project_uid,
            SessionStatus.FAILED,
            error=str(e)
        )
        
        # Publish error event
        await pubsub_handler.publish_to_stream_and_pubsub(
            session_id=session_id,
            event_type="error",
            event_data={
                "message": f"Generation failed: {str(e)}",
                "error": True
            },
            stream_handler=stream_handler,
            maxlen=5000
        )
        
        return {
            "success": False,
            "project_uid": project_uid,
            "error": str(e)
        }
    
    except asyncio.CancelledError as e:
        # CancelledError is raised by ARQ when job_timeout is exceeded.
        # It inherits from BaseException (not Exception) in Python 3.11+,
        # so it won't be caught by the except Exception handler above.
        # Without explicit handling, the session stays PROCESSING forever (stuck).
        # Use STOPPED (not FAILED) — this is a system-initiated cancellation,
        # not an application error. Consistent with context_worker.py.
        error_msg = f"Job cancelled (likely ARQ timeout): {type(e).__name__}"
        logger.warning(f"⚠️ {error_msg} for session {session_id}")
        
        if job_id and db_job:
            try:
                JobService.cancel_job(db_job, job_id)
            except Exception as job_error:
                logger.debug(f"Failed to cancel job during cleanup: {job_error}")
        
        try:
            await SessionService.update_status(
                project_uid,
                SessionStatus.STOPPED,
                error=error_msg
            )
            logger.info(f"✅ Session {project_uid} marked as STOPPED after cancellation")
        except Exception as status_error:
            logger.debug(f"Failed to update status during cleanup: {status_error}")
        
        try:
            await pubsub_handler.publish_to_stream_and_pubsub(
                session_id=session_id,
                event_type="error",
                event_data={"message": error_msg, "error": True},
                stream_handler=stream_handler,
                maxlen=5000
            )
        except Exception as publish_error:
            logger.debug(f"Failed to publish error event during cleanup: {publish_error}")
        
        return {
            "success": False,
            "project_uid": project_uid,
            "error": error_msg,
            "cancelled": True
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


async def cleanup_old_sessions(ctx):
    """
    Cron job to clean up old sessions.
    Runs daily at 2 AM.
    """
    redis = await get_redis()
    
    # This is a placeholder for future implementation
    # You can add logic to clean up sessions older than TTL
    logger.info("🧹 Running session cleanup cron job")


async def startup(ctx):
    """
    ARQ worker startup hook.
    
    Expands the default ThreadPoolExecutor so asyncio.to_thread() calls
    (LLM streaming ~80-160s each) don't starve the pool and block
    Redis DNS resolution / other async internals.
    
    Default pool = min(32, cpu_count+4) → only ~5 on Fly.io shared-cpu.
    With max_jobs=10, we need at least 10 threads for LLM + headroom.
    """
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=40))
    logger.info("✅ Thread pool expanded to 40 workers for generation worker")


# ARQ worker class for settings
class WorkerSettings:
    """ARQ worker configuration"""
    
    functions = [generate_website_task]
    
    cron_jobs = [
        cron(cleanup_old_sessions, hour=2, minute=0)
    ]
    
    on_startup = startup
    
    queue_name = "arq:queue"  # Default queue for generation
    max_jobs = 10  # Maximum concurrent jobs per worker
    job_timeout = 1200  # 20 minutes timeout per job (Claude streaming can take 250s+ and git push can be slow)
    keep_result = 3600  # Keep job results for 1 hour
    
    health_check_interval = 60
    handle_signals = True


# Set redis_settings at module level (will be evaluated when module is imported)
def get_redis_settings():
    """Get Redis settings from environment"""
    
    # Parse REDIS_URL
    redis_config = parse_redis_url(settings.redis_url)
    
    logger.info(f"🔧 ARQ Redis Config: host={redis_config['host']}, port={redis_config['port']}, db={redis_config['database']}")
    
    return RedisSettings(**redis_config)


# Configure redis_settings
WorkerSettings.redis_settings = get_redis_settings()