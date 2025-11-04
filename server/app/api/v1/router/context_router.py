from fastapi import APIRouter, Depends, HTTPException, status, Query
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

@router.post("/gencontext")
async def generate_website_context(
    request: ContextGenerationRequest,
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
        is_resuming = existing_session is not None and existing_session.status in [
            SessionStatus.PROCESSING, 
            SessionStatus.QUEUED
        ]
        
        # Validate prompt when not resuming
        if not is_resuming and not isqa and not request.prompt.strip():
            raise AppException(400, "Prompt is required", "BAD_REQUEST")
        
        # Create session if not resuming
        if not is_resuming:
            session_create = SessionCreate(
                project_uid=session_id,
                user_id=user_id,
                workspace_id=workspace_id,
                model="openai",
                prompt=request.prompt.strip() if not isqa else "QA Session",
                is_chat=False
            )
            await SessionService.create_session(session_create)
            
            # Enqueue background job to context queue
            arq_pool = await get_arq_pool()
            job = await arq_pool.enqueue_job(
                'context_generation_task',
                project_uid=project_uid,
                prompt=request.prompt.strip() if not isqa else "",
                user_id=user_id,
                project_id=project.id,
                workspace_id=workspace_id,
                isqa=isqa,
                questions=questions,
                _queue_name="arq:context"  # Route to context worker queue
            )
            logger.info(f"✅ Enqueued context job {job.job_id} for {project_uid}")
        else:
            logger.info(f"♻️ Resuming context generation for {project_uid}")
        
        # Return streaming response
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
        
    except Exception as e:
        logger.error(f"Context request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")
