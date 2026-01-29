from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from app.services.v1.model_service import model_service
from app.services.v1.streaming_service import StreamingService
from app.services.v1.context_service import context_service
from app.schemas.v1.context_schemas import (
    ContextGenerationRequest
)
import logging
import uuid

from app.core.exceptions import AppException
from app.data.dummy.poc_questions import QUESTIONS
from sqlalchemy.orm import Session
from app.models.database import get_db

# Import services
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService
from app.core.redis_client import get_arq_pool
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import SessionCreate, SessionStatus



logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()

@router.get("/context/status/{project_uid}")
async def get_context_status(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get current context generation status for a project.
    
    Returns:
    - status: QUEUED, PROCESSING, COMPLETED, STOPPED, FAILED
    - progress: 0-100
    - last_event_id: Last event ID for resume
    - error: Error message if failed
    """
    try:
        # Get user ID for verification
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info).id
        
        # Get session using context session ID
        session_id = f"context_{project_uid}"
        session_data = await SessionService.get_session(session_id)
        
        if not session_data:
            raise AppException(404, "No active context generation found for this project", "NOT_FOUND")
        
        # Verify ownership
        if session_data.user_id != user_id:
            raise AppException(403, "Unauthorized access to project", "FORBIDDEN")
        
        logger.info(f"📊 Context status: project_uid={project_uid}, status={session_data.status}, progress={session_data.progress}")
        
        # Return status
        return {
            "project_uid": project_uid,
            "status": session_data.status,
            "progress": session_data.progress,
            "last_event_id": session_data.last_event_id,
            "error": session_data.error,
            "prompt": session_data.prompt if hasattr(session_data, 'prompt') else None,
            "created_at": session_data.created_at,
            "updated_at": session_data.updated_at
        }
    
    except AppException:
        raise
    except Exception as e:
        logger.error(f"Context status check error: {e}")
        raise AppException(500, "Failed to fetch context status", "INTERNAL_ERROR")


@router.post("/gencontext")
async def generate_website_context(
    request: ContextGenerationRequest,
    fastapi_request: Request,  # Add FastAPI Request to access middleware context
    last_event_id: str = Query(None),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    project_uid: str = None
):
    """
    Generate business context with streaming progress.
    
    - **project_uid**: Project identifier
    - **last_event_id**: Resume from this event ID (optional)
    
    Flow:
    1. Create session and enqueue background job
    2. Return SSE stream from Redis (replay + live)
    3. Client can reconnect with last_event_id to resume
    """
    # Initialize variables for error handling scope
    project_uid = None
    
    try:
        # Get user and project
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info).id
        project_uid = request.project_uid or project_uid
        
        project_service = ProjectService(db)
        project = project_service.check_and_increment_request_count(project_uid, user_id)
        workspace_id = project.workspace_id
        
        isqa = request.isqa
        questions = request.qa
        
        logger.info(f"Context request: project_uid={project_uid}, isqa={isqa}, last_event_id={last_event_id}")
        
        # Check if session exists (resume vs new)
        session_id = f"context_{project_uid}"
        existing_session = await SessionService.get_session(session_id)
        
        # Determine if we should start a new job or just stream existing data
        should_enqueue_job = False
        
        # IMPORTANT: QA sessions always need to enqueue a new job to process answers
        if isqa:
            should_enqueue_job = True
            logger.info(f"📝 QA session detected - enqueueing new job to process answers")
        elif existing_session is None:
            # No session exists - create new and enqueue job
            should_enqueue_job = True
            logger.info(f"🆕 No existing session, creating new")
        elif existing_session.status in [SessionStatus.PROCESSING, SessionStatus.QUEUED]:
            # Session is active - just stream (user reconnecting)
            should_enqueue_job = False
            logger.info(f"♻️ Active session found (status={existing_session.status}), streaming existing")
        elif existing_session.status == SessionStatus.COMPLETED:
            # Session completed successfully - just replay events, never restart
            should_enqueue_job = False
            logger.info(f"📼 Completed session found, replaying events only")
        elif existing_session.status in [SessionStatus.FAILED, SessionStatus.STOPPED]:
            # CHECKPOINT RETRY LOGIC - Context jobs may support retry in future
            # For now, allow restart on failure
            should_enqueue_job = True
            logger.info(f"� {existing_session.status} session found, restarting job")
        else:
            # Unknown status - create new session
            should_enqueue_job = True
            logger.info(f"⚠️ Unknown session status ({existing_session.status}), creating new")
        
        # Create session and enqueue job only if needed
        if should_enqueue_job:
            # CRITICAL: Create session FIRST with QUEUED status (BEFORE enqueuing job)
            # This prevents race condition where user refreshes immediately after request
            # and status API returns "not_started" (because session doesn't exist yet)
            # which makes UI think no job is running and allows duplicate requests
            session_create = SessionCreate(
                project_uid=project_uid,  # Store actual project_uid
                user_id=user_id,
                workspace_id=workspace_id,
                prompt=request.prompt.strip() if not isqa else "QA Session",
                is_chat=False,
                session_id=session_id,  # Use custom session_id for Redis key
                current_phase="context_generation",
                current_step="web_search"
            )
            await SessionService.create_session(session_create, job_id=None)  # Creates with QUEUED status
            
            action = "Creating" if not existing_session else "Resetting"
            logger.info(f"✅ {action} session for {session_id} with status QUEUED (visible to status API)")
            
            # THEN enqueue background job to context queue with error handling
            try:
                # Get request_id and session_id from FastAPI request state (set by middleware)
                request_id = getattr(fastapi_request.state, 'request_id', None)
                api_session_id = getattr(fastapi_request.state, 'session_id', None)
                
                arq_pool = await get_arq_pool()
                job = await arq_pool.enqueue_job(
                    'context_generation_task',
                    project_uid=project_uid,
                    prompt=request.prompt.strip(),
                    user_id=user_id,
                    project_id=project.id,
                    workspace_id=workspace_id,
                    isqa=isqa,
                    questions=questions,
                    request_id=request_id,  # Pass request ID for correlation
                    api_session_id=api_session_id,  # Pass session ID for tracking
                    _queue_name="arq:context"  # Route to context worker queue
                )
                logger.info(f"✅ Enqueued context job {job.job_id} for {project_uid}")
                
                # Update session with job_id for tracking
                await SessionService.update_session_job_id(session_id, job.job_id)
            except Exception as enqueue_error:
                logger.error(f"❌ Failed to enqueue context job for {project_uid}: {enqueue_error}", exc_info=True)
                # Set status to FAILED if job enqueuing fails
                await SessionService.update_status(session_id, SessionStatus.FAILED, error=f"Failed to enqueue job: {str(enqueue_error)}")
                raise AppException(500, f"Failed to enqueue context generation job: {str(enqueue_error)}", "JOB_ENQUEUE_FAILED")
        
        # Return streaming response (will replay from last_event_id if provided)
        return StreamingResponse(
            context_service.stream_from_redis(
                project_uid=project_uid,
                user_id=user_id,
                last_event_id=last_event_id
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*",
                "X-Project-ID": project_uid
            }
        )
        
    except AppException as app_err:
        # Handle known application errors (404, 403, etc.) as SSE stream
        # Note: Checkpoint retry logic runs BEFORE this, so errors here don't affect resume capability
        logger.error(f"Context request app error: {app_err}", exc_info=True)
        
        # Capture variables for nested function
        error_message = str(app_err)
        error_status_code = getattr(app_err, 'status_code', 500)
        
        async def app_error_stream():
            import json
            error_data = {
                "success": False,
                "project_uid": project_uid,
                "message": error_message,
                "error": True,
                "error_type": "application_error",
                "status_code": error_status_code
            }
            yield f"event: error\ndata: {json.dumps(error_data)}\n\n"
        
        return StreamingResponse(
            app_error_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*"
            }
        )
    except Exception as e:
        # Catch all other errors: stream errors, server errors, internal API errors, worker errors
        # Note: Checkpoint retry logic runs BEFORE this, so errors here don't affect resume capability
        error_type = type(e).__name__
        error_message = f"Failed to start context generation: {str(e)}"
        logger.error(f"Context request error ({error_type}): {e}", exc_info=True)
        
        # Return error as SSE stream
        async def error_stream():
            import json
            error_data = {
                "success": False,
                "project_uid": project_uid,
                "message": error_message,
                "error": True,
                "error_type": error_type
            }
            yield f"event: error\ndata: {json.dumps(error_data)}\n\n"
        
        return StreamingResponse(
            error_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*"
            }
        )
