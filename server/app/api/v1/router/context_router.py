from fastapi import APIRouter, Depends, HTTPException, status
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



logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()

@router.post("/gencontext")
async def generate_website_context(
    request: ContextGenerationRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    project_uid: str = None  # Optional URL parameter
):
    """ Generate or retrieve website context using AI models.

    - **project_uid**: Pass existing project_uid to get cached conversation context
    - **ischat**: Chat mode (true) vs Implementation mode (false)
    - Memory is automatically retrieved based on project_uid
    """

    try:
        # Use project_uid as primary key for memory
        # GET current user
        service = UserService(db)
        user_id = service.get_user_from_user_info(user_info).id
        project_uid = request.project_uid or project_uid
        # Get Project Details and check request limits
        project_service = ProjectService(db)
        project = project_service.check_and_increment_request_count(project_uid, user_id)

        workspace_id = project.workspace_id
        # Get question answering mode
        isqa = request.isqa
        questions = request.qa
        # Log clean info
        cache_status = "cached" if (project_uid or request.project_uid) else "new"
        mode = "isqa" if isqa else "context_generating"
        logger.info(f"Stream: {user_info} | {mode} | Project: {project_uid} ({cache_status})")
        
       
        logger.info(f"User ID: {user_id}")
        # Use context service to generate business context
        try:
            response = await context_service.generate_business_context(
                user_prompt=request.prompt,
                project_uid=project_uid,
                project_id=project.id,
                user_id=user_id,
                workspace_id=workspace_id,
                isqa=isqa,
                questions=questions,
                db=db
            )
            
            return response
            
        except Exception as model_error:
            logger.error(f"Context service error: {model_error}")
            # Return fallback response with proper structure
            return {
                "success": False,
                "project_uid": project_uid,
                "response": "Unable to generate context at this time.",
                "questions": "",
                "message": "Fallback questions provided due to service error",
                "type": "fallback"
            }
        
    except Exception as e:
        logger.error(f"Context request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")
