from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from app.services.v1.git_service import git_service
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from app.schemas.v1.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)
import logging
import asyncio
from asyncio import TimeoutError as AsyncTimeoutError

from app.core.exceptions import AppException
from sqlalchemy.orm import Session
from app.models.database import get_db

#import services
from app.models.chat_history import ChatHistory
from app.services.v1.user_service import UserService
from app.services.v1.streaming_service import StreamingService
from app.services.v1 import model_service
from app.services.v1.project_service import ProjectService
from app.services.v1.chat_history_service import ChatHistoryService
from app.utils.resume_helper import can_resume

#import tables
from app.models.project import Project
from app.core.redis_client import get_arq_pool
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import SessionCreate, SessionStatus
from app.core.redis_handlers import StreamHandler
from app.core.redis_client import redis_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()


def get_all_checkpoints_with_defaults(actual_checkpoints: dict) -> dict:
    """
    Return all checkpoints with 'not_started' as default, overlaying actual data.
    This ensures all checkpoints appear in response even if not yet touched.
    """
    # Define all possible checkpoints with default "not_started" status
    default_structure = {
        "context_generation": {
            "web_search": {"status": "not_started"},
            "scraping": {"status": "not_started"},
            "questions": {"status": "not_started"}
        },
        "website_generation": {
            "ai_generation": {"status": "not_started"},
            "file_saved": {"status": "not_started"},
            "git_commit": {"status": "not_started"},
            "deployment": {"status": "not_started"}
        }
    }
    
    # Overlay actual checkpoint data
    for phase in ["context_generation", "website_generation"]:
        if phase in actual_checkpoints:
            phase_data = actual_checkpoints[phase]
            for checkpoint_name, checkpoint_data in phase_data.items():
                if checkpoint_name != "last_updated" and isinstance(checkpoint_data, dict):
                    # Overlay actual checkpoint data, but exclude db_ref from response
                    cleaned_checkpoint = {k: v for k, v in checkpoint_data.items() if k != "db_ref"}
                    default_structure[phase][checkpoint_name] = cleaned_checkpoint
    
    return default_structure


@router.post("/generate", response_model=GenerateResponse)
async def generate_website(
    request: GenerateRequest, user_info: dict = Depends(verify_token)
):
    """
    Generate website content using AI models.

    - **prompt**: Description of the website to generate
    - **model**: AI model to use (openai, claude)
    - **use_fallback**: Whether to use fallback models if primary fails
    """
    logger.info(
        f"User {user_info} requesting website generation with {request.model}"
    )

    response = await model_service.generate_website(request)

    if not response.success:
        logger.error(
            f"Generation failed for user {user_info}: {response.message}", exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    logger.info(
        f"Successfully generated website for user {user_info} using {response.model_used}"
    )
    return response


@router.get("/models", response_model=AvailableModelsResponse)
async def get_available_models(user_info: dict = Depends(verify_token)):
    """Get list of available AI models."""
    logger.info(
        "Available models requested", extra={"user_info": user_info}
    )

    # Use model_manager instead of model_service
    available_list = model_manager.get_available_models()
    current_fallback = None

    # Based on your model_manager.py: OpenAI is hardcoded as first fallback
    if "claude" in available_list and "openai" in available_list:
        current_fallback = "openai"
    elif "claude" not in available_list and "openai" in available_list:
        current_fallback = None  # No fallback when OpenAI is primary

    model_response = AvailableModelsResponse(
        available_models=available_list,
        total_count=len(available_list),
        model_info={"primary": "claude", "current_fallback": current_fallback},
    )

    return model_response


@router.post("/preview", response_class=HTMLResponse)
async def preview_website(
    request: GenerateRequest, user_info: dict = Depends(verify_token)
):
    """
    Generate and preview website content directly as HTML.
    """
    logger.info(f"User {user_info} requesting website preview")

    response = await model_service.generate_website(request)

    if not response.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    # Use the content field for HTML response (not code)
    return HTMLResponse(content=response.content)


@router.post("/generate/stream")
async def generate_website_stream(
    request: GenerateRequest,
    fastapi_request: Request,  # Add FastAPI Request to access middleware context
    last_event_id: str = None,  # For resume support
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Event-driven streaming endpoint with resume capability.
    
    - **project_uid**: Used by LangChain memory for conversation context
    - **ischat**: Chat mode (true) vs Implementation mode (false)
    - **last_event_id**: Resume from this event ID (optional query param)
    
    Flow:
    1. Create session and enqueue background job
    2. Return SSE stream from Redis (replay + live)
    3. Client can reconnect with last_event_id to resume
    """
    
    # Initialize variables for error handling scope
    project_uid = None
    isChat = False
    
    try:        
        isChat = request.isChat
        project_uid = request.project_uid
        files = request.files or []
        
        # Log resume parameters
        logger.info(f"📥 Stream request: project_uid={project_uid}, last_event_id={last_event_id}")
        
        # Check if session already exists (resume vs new generation)
        existing_session = await SessionService.get_session(project_uid) if project_uid else None
        
        # Determine if we should start a new job or just stream existing data
        should_enqueue_job = False
        
        # PRIORITY 1: Check if session exists first
        if existing_session is None:
            # No session exists - always create new job regardless of last_event_id
            should_enqueue_job = True
            logger.info(f"🆕 No existing session, creating new")
            
        # PRIORITY 2: Check session status before considering last_event_id
        elif existing_session.status in [SessionStatus.PROCESSING, SessionStatus.QUEUED]:
            # DUPLICATE REQUEST DETECTION:
            # If session is active AND no last_event_id provided = duplicate concurrent request (REJECT)
            # If last_event_id provided = legitimate reconnection attempt (ALLOW)
            if last_event_id:
                # Reconnecting to existing stream - allow streaming
                should_enqueue_job = False
                logger.info(f"♻️ Client reconnecting to active session (status={existing_session.status}, last_event_id={last_event_id})")
            else:
                # Active job already running - reject duplicate request
                logger.warning(f"🚫 Duplicate request rejected: job already {existing_session.status.value} for {project_uid}")
                raise AppException(409, f"Generation already {existing_session.status.value}. Please wait for completion or reconnect to existing stream.", "JOB_IN_PROGRESS")
            
        elif existing_session.status == SessionStatus.COMPLETED:
            # Completed session
            if last_event_id:
                # User wants to replay completed session
                should_enqueue_job = False
                logger.info(f"📼 Replaying completed session (last_event_id={last_event_id})")
            else:
                # No last_event_id - it's a NEW update request
                # Clear old Redis stream so only new events are streamed
                should_enqueue_job = True
                logger.info(f"🆕 Completed session found - starting NEW generation (update request), will clear old stream")
            
        elif existing_session.status in [SessionStatus.FAILED, SessionStatus.STOPPED]:
            # CHECKPOINT RETRY LOGIC - Check if can resume from checkpoint
            resume_info = await can_resume(project_uid, job_type="generation")
            
            if resume_info["can_resume"]:
                # Resume from last completed checkpoint
                should_enqueue_job = True
                resume_from = resume_info["resume_from_checkpoint"]
                logger.info(f"🔄 Resuming from checkpoint: {resume_from}")
                
                # Update session to PROCESSING for resume
                await SessionService.update_status(project_uid, SessionStatus.PROCESSING)
            else:
                # Cannot resume - start fresh
                should_enqueue_job = True
                logger.info(f"🔁 Cannot resume, restarting job from beginning")
        else:
            # Unknown status - create new session
            should_enqueue_job = True
            logger.info(f"⚠️ Unknown session status ({existing_session.status}), creating new")
        
        is_resuming = existing_session is not None and existing_session.status in [
            SessionStatus.PROCESSING, 
            SessionStatus.QUEUED
        ]
        
        # Simple logging without update/new distinction
        cache_status = "cached" if project_uid else "new"
        mode = "Chat" if isChat else "Implementation"
        logger.info(f"Stream: {user_info} | {mode} | Project: {project_uid} ({cache_status})")

        # GET current user
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info).id
        project_service = ProjectService(db)
        
        # Check request limits and increment count
        try:
            project = project_service.check_and_increment_request_count(project_uid, user_id)
            logger.info(f"✅ Project found: {project.project_uid if hasattr(project, 'project_uid') else 'N/A'}")
            workspace_id = project.workspace_id
        except Exception as e:
            logger.error(f"❌ Failed to get project: {e}", exc_info=True)
            raise AppException(404, f"Project not found: {project_uid}", "NOT_FOUND")

        if workspace_id is None:
            raise AppException(400, f"Workspace ID NOT FOUND for project {project_uid}", "BAD_REQUEST") 
         
        logger.info(f"Stream: User ID {user_id}")
        
        # Log session status and decision
        if existing_session:
            logger.info(f"📊 Existing session: status={existing_session.status}, should_enqueue={should_enqueue_job}, is_resuming={is_resuming}")
        else:
            logger.info(f"🆕 No existing session, should_enqueue={should_enqueue_job}, is_resuming={is_resuming}")
        
        # Enqueue background job only if should_enqueue_job is True AND not resuming active session
        if should_enqueue_job and not is_resuming:
            # Clear old Redis stream BEFORE starting new job
            stream_handler = StreamHandler(redis_client)
            logger.info(f"🧹 Attempting to clear stream: events:generation_{project_uid}")
            try:
                cleared = await stream_handler.clear_stream(f"generation_{project_uid}", stream_prefix="events")
                if cleared:
                    logger.info(f"🗑️ Cleared old event stream before new generation: {project_uid}")
                else:
                    logger.warning(f"⚠️ No old stream to clear (or clearing failed) for: {project_uid}")
            except Exception as e:
                logger.error(f"❌ Exception while clearing stream for {project_uid}: {e}", exc_info=True)
            
            arq_pool = await get_arq_pool()
            
            logger.info(f"🎬 Starting new generation for project {project_uid}")

            # Serialize project for worker (dict instead of SQLAlchemy object)
            project_dict = {
                "id": project.id,
                "project_uid": project.project_uid,
                "workspace_id": project.workspace_id,
                "creator_id": project.creator_id,
                "name": project.name,
                "dev_mode": project.dev_mode if hasattr(project, 'dev_mode') else False,
                # Add other necessary fields
            }
            logger.info(f"Project dict for worker: {project_dict}")
            
            # CRITICAL: Create session FIRST with QUEUED status (BEFORE enqueuing job)
            # This prevents race condition where user refreshes immediately after request
            # and status API returns "not_started" (because session doesn't exist yet)
            # which makes UI think no job is running and allows duplicate requests
            session_create = SessionCreate(
                project_uid=project_uid,
                user_id=user_id,
                workspace_id=workspace_id,
                prompt=request.prompt.strip(),
                is_chat=isChat,
                current_phase="website_generation",
                current_step="ai_generation"
            )
            await SessionService.create_session(session_create, job_id=None)  # Creates with QUEUED status
            
            action = "Creating" if not existing_session else "Resetting"
            logger.info(f"✅ {action} session for {project_uid} with status QUEUED (visible to status API)")
            
            try:
                # Get request_id and session_id from FastAPI request state (set by middleware)
                request_id = getattr(fastapi_request.state, 'request_id', None)
                api_session_id = getattr(fastapi_request.state, 'session_id', None)
                
                job = await arq_pool.enqueue_job(
                    'generate_website_task',
                    project_uid=project_uid,
                    prompt=request.prompt.strip(),
                    user_id=user_id,
                    model=request.model.lower(),
                    project=project_dict,
                    workspace_id=workspace_id,
                    is_chat=isChat,
                    selected_element=request.selected_element,
                    files=files,
                    errors=request.errors,
                    request_id=request_id,  # Pass request ID for correlation
                    api_session_id=api_session_id  # Pass session ID for tracking
                )
                logger.info(f"✅ Enqueued job {job.job_id} for project {project_uid}")
                
                # Update session with job_id for tracking
                await SessionService.update_session_job_id(project_uid, job.job_id)
            except Exception as enqueue_error:
                logger.error(f"❌ Failed to enqueue job for {project_uid}: {enqueue_error}", exc_info=True)
                # Set status to FAILED if job enqueuing fails
                await SessionService.update_status(project_uid, SessionStatus.FAILED, error=f"Failed to enqueue job: {str(enqueue_error)}")
                raise AppException(500, f"Failed to enqueue generation job: {str(enqueue_error)}", "JOB_ENQUEUE_FAILED")
        elif is_resuming:
            # Resuming active generation - preserve existing session
            logger.info(f"♻️ Resuming active generation (status={existing_session.status}, last_event_id={existing_session.last_event_id})")
        else:
            # Just streaming existing session
            if existing_session:
                logger.info(f"♻️ Streaming existing session (last_event_id: {existing_session.last_event_id})")
            else:
                logger.info(f"⚠️ No session to stream - this shouldn't happen")

        # Return streaming response from Redis
        return StreamingResponse(
            StreamingService.stream_from_redis(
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
                "X-Project-ID": project_uid,
                "X-Cache-Status": cache_status,
                "X-Is-Resuming": "true" if is_resuming else "false"
            }
        )
        
    except AppException as app_err:
        # Handle known application errors (404, 403, etc.) as SSE stream
        # Note: Checkpoint retry logic runs BEFORE this, so errors here don't affect resume capability
        logger.error(f"Generate stream app error: {app_err}", exc_info=True)
        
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
        error_message = f"Failed to start generation: {str(e)}"
        logger.error(f"Generate stream error ({error_type}): {e}", exc_info=True)
        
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


@router.get("/project/status/{project_uid}")
async def get_project_status(
    project_uid: str,
    job_type: str = None,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Fast status check with checkpoint tracking.
    Optimized for minimal latency - Redis first, DB fallback only if needed.
    """
    try:        
        # Validate project_uid parameter
        if not project_uid or not project_uid.strip():
            raise AppException(400, "Invalid project_uid provided", "VALIDATION_ERROR")
        
        # Get user ID - single query
        user_id = UserService(db).get_user_from_user_info(user_info).id
        
        # Determine which sessions to check based on job_type
        # Use correct session_id format to match what workers create
        session_ids_to_check = []
        if job_type == "context":
            # Context worker uses session:context_{project_uid}
            session_ids_to_check = [f"context_{project_uid}"]
        elif job_type == "generation":
            # Generation worker uses session:{project_uid}
            session_ids_to_check = [project_uid]
        else:
            # Check both context and generation sessions
            session_ids_to_check = [f"context_{project_uid}", project_uid]
        
        # Try Redis first - check all relevant sessions
        session_data = None
        session_id = None
        
        for sid in session_ids_to_check:
            session_data = await SessionService.get_session(sid)
            if session_data:
                session_id = sid
                # Prioritize PROCESSING status
                if session_data.status == SessionStatus.PROCESSING:
                    break
        
        logger.info(f"🔍 Redis lookup: session_id={session_id}, found={session_data is not None}")
        
        if session_data:
            # Fast path: Active session in Redis
            if session_data.user_id != user_id:
                raise AppException(403, "Unauthorized", "FORBIDDEN")
            
            # Get checkpoints from Redis
            checkpoints = await SessionService.get_all_checkpoints(project_uid)
            
            # Overlay actual checkpoints onto default structure with all checkpoints
            checkpoints = get_all_checkpoints_with_defaults(checkpoints)
            
            logger.info(f"📊 Checkpoints found: {list(checkpoints.keys()) if checkpoints else 'None'}")
            
            # Filter if needed
            if job_type == "context":
                checkpoints = {"context_generation": checkpoints.get("context_generation", {})}
            elif job_type == "generation":
                checkpoints = {"website_generation": checkpoints.get("website_generation", {})}
            
            # Find current step (fast lookup)
            current_phase = current_step = None
            last_completed_phase = last_completed_step = None
            
            for phase, steps_map in [("context_generation", ["web_search", "scraping", "questions"]),
                                      ("website_generation", ["ai_generation", "file_saved", "git_commit", "deployment"])]:
                phase_data = checkpoints.get(phase, {})
                for step in steps_map:
                    step_data = phase_data.get(step, {})
                    if step_data.get("status") == "processing":
                        # Prioritize processing status - return immediately
                        current_phase, current_step = phase, step
                        break
                    elif step_data.get("status") == "completed":
                        # Track last completed checkpoint across all phases
                        last_completed_phase, last_completed_step = phase, step
                
                # If found processing, stop searching
                if current_phase and current_step:
                    break
            
            # If no processing step, use last completed
            if not current_phase:
                current_phase, current_step = last_completed_phase, last_completed_step
            
            # If still no phase (QUEUED/PROCESSING with no checkpoints yet), use session's stored phase
            if not current_phase and session_data.status in [SessionStatus.QUEUED, SessionStatus.PROCESSING]:
                # Use explicitly stored phase from session (more reliable than key format inference)
                if session_data.current_phase:
                    current_phase = session_data.current_phase
                    # Set default first step based on phase
                    if current_phase == "context_generation":
                        current_step = "web_search"
                    elif current_phase == "website_generation":
                        current_step = "ai_generation"
                else:
                    # ERROR: current_phase should ALWAYS be set when session is created
                    # If it's missing, something is broken with session creation
                    logger.error(f"❌ CRITICAL: Session {session_id} missing current_phase field!", exc_info=True)
                    raise AppException(500, "Session data incomplete - missing phase information", "SESSION_DATA_ERROR")
            
            return {
                "project_uid": project_uid,
                "status": session_data.status.value,
                "progress": session_data.progress,
                "current_phase": current_phase,
                "current_step": current_step,
                "checkpoints": checkpoints,
                "last_event_id": session_data.last_event_id,
                "error": session_data.error,
                "prompt": session_data.prompt if hasattr(session_data, 'prompt') else None
            }
        
        # Slow path: Check DB for historical data from jobs table (only if no Redis session)
        from app.models.job import Job, JobType
        
        try:
            # Validate project exists and belongs to user
            project = db.query(Project).filter(
                Project.project_uid == project_uid,
                Project.creator_id == user_id
            ).first()
            
            if not project:
                raise AppException(404, "Project not found", "NOT_FOUND")
        except AppException:
            raise
        except Exception as db_error:
            logger.error(f"❌ Database error querying project: {db_error}", exc_info=True)
            raise AppException(500, f"Database error: {str(db_error)}", "DATABASE_ERROR")
        
        # Validate project_uid field integrity
        if not hasattr(project, 'project_uid') or not project.project_uid:
            raise AppException(400, "Project data incomplete - missing project_uid", "VALIDATION_ERROR")
        
        try:
            # Get latest completed jobs from jobs table
            query = db.query(Job).filter(
                Job.project_id == project.id,
                Job.job_status.in_(["completed", "failed"])
            )
            
            # Filter by job_type if specified
            if job_type == "context":
                query = query.filter(Job.job_type == JobType.CONTEXT)
            elif job_type == "generation":
                query = query.filter(Job.job_type == JobType.GENERATION)
            
            # Order by completed_at (nulls last) or updated_at as fallback
            jobs = query.order_by(Job.completed_at.desc().nullslast(), Job.updated_at.desc()).all()
        except Exception as db_error:
            logger.error(f"❌ Database error querying jobs: {db_error}", exc_info=True)
            raise AppException(500, f"Database error querying jobs: {str(db_error)}", "DATABASE_ERROR")
        
        if not jobs:
            # No completed jobs - check deployment status to determine if project is deployed
            from app.models.deployment import Deployment, DeploymentStatus
            
            try:
                deployment = db.query(Deployment).filter(
                    Deployment.project_id == project.id,
                    Deployment.status == DeploymentStatus.DEPLOYED
                ).first()
                
                if deployment:
                    # Project is deployed - assume all steps completed
                    logger.info(f"✅ No jobs found but deployment exists for {project_uid} - returning completed status")
                    return {
                        "project_uid": project_uid,
                        "status": "completed",
                        "progress": 100,
                        "current_phase": "website_generation",
                        "current_step": "deployment",
                        "checkpoints": {
                            "context_generation": {
                                "web_search": {"status": "completed"},
                                "scraping": {"status": "completed"},
                                "ai_questions": {"status": "completed"}
                            },
                            "website_generation": {
                                "ai_generation": {"status": "completed"},
                                "file_saved": {"status": "completed"},
                                "git_commit": {"status": "completed"},
                                "deployment": {"status": "completed"}
                            }
                        },
                        "last_event_id": None,
                        "error": None,
                        "prompt": None
                    }
            except Exception as deploy_error:
                logger.warning(f"⚠️ Error checking deployment: {deploy_error}")
            
            # No jobs and no deployment - return "not started" with default phase
            logger.info(f"📭 No jobs or deployment found for {project_uid} - returning not_started")
            return {
                "project_uid": project_uid,
                "status": "not_started",
                "progress": 0,
                "current_phase": "context_generation",  # Default starting phase
                "current_step": "web_search",  # Default starting step
                "checkpoints": {
                    "context_generation": {} if job_type in [None, "context"] else {},
                    "website_generation": {} if job_type in [None, "generation"] else {}
                },
                "last_event_id": None,
                "error": None,
                "prompt": None
            }
        
        # Build checkpoints from job history
        checkpoints = {}
        current_phase = None
        current_step = None
        overall_status = "completed"
        
        for job in jobs:
            phase_key = "context_generation" if job.job_type == JobType.CONTEXT else "website_generation"
            
            if phase_key not in checkpoints:
                checkpoints[phase_key] = {}
            
            # Convert checkpoints_history to checkpoint format
            if job.checkpoints_history:
                for checkpoint in job.checkpoints_history:
                    step_name = checkpoint.get("checkpoint_name")
                    checkpoints[phase_key][step_name] = {
                        "status": checkpoint.get("status"),
                        "timestamp": checkpoint.get("completed_at") or checkpoint.get("started_at")
                    }
                    
                    # Track last completed step
                    if checkpoint.get("status") == "completed":
                        current_phase = phase_key
                        current_step = step_name
            
            # Update overall status if any job failed
            if job.job_status == "failed":
                overall_status = "failed"
        
        # CRITICAL: Check deployment status to verify if project is fully deployed
        # Even if jobs show incomplete checkpoints, deployment indicates completion
        from app.models.deployment import Deployment, DeploymentStatus
        
        try:
            deployment = db.query(Deployment).filter(
                Deployment.project_id == project.id,
                Deployment.status == DeploymentStatus.DEPLOYED
            ).first()
            
            if deployment:
                # Deployment exists - override with completed status
                logger.info(f"✅ Deployment found for {project_uid} - marking as completed")
                overall_status = "completed"
                current_phase = "website_generation"
                current_step = "deployment"
                
                # Ensure deployment checkpoint is marked as completed
                if "website_generation" not in checkpoints:
                    checkpoints["website_generation"] = {}
                checkpoints["website_generation"]["deployment"] = {
                    "status": "completed",
                    "timestamp": deployment.created_at.isoformat() if hasattr(deployment, 'created_at') else None
                }
            else:
                # No deployment → check what job history shows
                if not current_phase:
                    # No phase from job history → default to context_generation
                    logger.info(f"📋 No deployment, no phase from jobs, defaulting to context_generation for {project_uid}")
                    current_phase = "context_generation"
                    current_step = "questions"
        except Exception as deploy_check_error:
            logger.warning(f"⚠️ Error checking deployment during job history lookup: {deploy_check_error}")
        
        # Safe access to job data
        prompt_value = None
        error_message = None
        try:
            if jobs and jobs[0].input_data and isinstance(jobs[0].input_data, dict):
                prompt_value = jobs[0].input_data.get("prompt")
            if jobs and jobs[0].job_status == "failed" and overall_status != "completed":
                # Only use job error if not overridden by deployment
                error_message = jobs[0].error_message
        except (KeyError, AttributeError, IndexError) as e:
            logger.warning(f"⚠️ Error accessing job data: {e}")
        
        return {
            "project_uid": project_uid,
            "status": overall_status,
            "progress": 100 if overall_status == "completed" else 0,
            "current_phase": current_phase,
            "current_step": current_step,
            "checkpoints": checkpoints,
            "last_event_id": None,
            "error": error_message,
            "prompt": prompt_value
        }
    
    except AppException:
        raise
    except Exception as e:
        logger.error(f"Status check error: {e}", exc_info=True)
        raise AppException(500, "Failed to fetch status", "INTERNAL_ERROR")
    



@router.get("/generate/{project_uid}")
async def get_generated_content(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get generated content and chat history for a project.
    Auto-syncs with GitHub development branch before fetching data.
    """
    try:
        # Get user ID and project efficiently
        service = UserService(db)
        project_service = ProjectService(db)
        user_id = service.get_user_from_user_info(user_info).id        
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found or access denied"
            )
        
        # Extract project data for response
        project_id = project.id
        workspace_id = project.workspace_id
        preview_url = project.preview_url
        project_name = project.name
        dev_mode = project.dev_mode
        
        # Automatically sync with GitHub development branch with timeout
        try:
            sync_result = await asyncio.wait_for(
                git_service.pull_development_branch_async(project_uid),
                timeout=30.0  # 10 second timeout
            )
            
            if not sync_result.get("success"):
                error_msg = sync_result.get('error', 'Unknown error')
                logger.error(f"❌ GitHub sync failed for {project_uid}: {error_msg}", exc_info=True)
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Chat history not found"
                )
            
            logger.info(f"✅ Auto-synced {sync_result.get('files_updated', 0)} files for project {project_uid}")
                
        except AsyncTimeoutError:
            logger.error(f"⏱️ GitHub sync timeout for project {project_uid}", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )
        except HTTPException:
            # Re-raise HTTP exceptions
            raise
        except Exception as sync_error:
            logger.error(f"❌ GitHub sync error for {project_uid}: {sync_error}", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )

        # Single query to get chat history using project ID and workspace ID
        chat_record = ChatHistoryService.get_chat_history(db, project_id, user_id, workspace_id)

        if not chat_record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat history not found"
            )
            
        # Extract chat history safely - check both 'messages' and 'chat_history' keys
        chat_history_data = []
        if chat_record.chat_history:
            if isinstance(chat_record.chat_history, dict):
                # Try 'messages' key first (from snapshot service), then 'chat_history' key
                chat_history_data = chat_record.chat_history.get("messages", []) or chat_record.chat_history.get("chat_history", [])
            elif isinstance(chat_record.chat_history, list):
                chat_history_data = chat_record.chat_history
        
        logger.info(f"Extracted chat history: {len(chat_history_data)} messages")
        # Return data (from GitHub if synced, otherwise cached)
        return {
            "project_uid": project_uid,
            "preview_url": preview_url,
            "project_name": project_name,
            "dev_mode": dev_mode,
            "chat_history": chat_history_data,
            "workspace_id": chat_record.workspace_id,
            "created_at": chat_record.created_at.isoformat(),
            "updated_at": chat_record.updated_at.isoformat()
        }
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error Processing project {project_uid}: {e} type: {type(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}"
        )
