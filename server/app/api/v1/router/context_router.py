from fastapi import APIRouter, Depends, HTTPException, status
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from ..services.model_service import model_service
from ..services.streaming_service import StreamingService
from ..services.context_service import context_service
from ..schemas.context_schemas import (
    ContextGenerationRequest
)
import logging
import uuid

from app.core.exceptions import AppException
from app.data.dummy.poc_questions import QUESTIONS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()

@router.post("/gencontext")
async def generate_website_context(
    request: ContextGenerationRequest,
    current_user: dict = Depends(verify_token),
    project_id: str = None  # Optional URL parameter
):
    """ Generate or retrieve website context using AI models.
    
    - **project_id**: Pass existing project_id to get cached conversation context
    - **ischat**: Chat mode (true) vs Implementation mode (false)
    - Memory is automatically retrieved based on project_id
    """
    
    try:        
        # Clean approach: Use project_id as primary key for memory
        final_project_id = (
            project_id or 
            request.project_id or 
            str(uuid.uuid4())[:8] 
        )
        # Get question answering mode
        isqa = request.isqa
        questions = request.qa
        # Log clean info
        cache_status = "cached" if (project_id or request.project_id) else "new"
        mode = "isqa" if isqa else "context_generating"
        logger.info(f"Stream: {current_user.get('username')} | {mode} | Project: {final_project_id} ({cache_status})")
        
        # Use context service to generate business context
        try:
            response = await context_service.generate_business_context(
                user_prompt=request.prompt,
                project_id=final_project_id,
                user_id=current_user.get('user_id'),
                isqa=isqa,
                questions=questions
            )
            
            return response
            
        except Exception as model_error:
            logger.error(f"Context service error: {model_error}")
            # Return fallback response with proper structure
            return {
                "success": False,
                "project_id": final_project_id,
                "response": "Unable to generate context at this time.",
                "questions": QUESTIONS,
                "message": "Fallback questions provided due to service error",
                "type": "fallback"
            }
        
    except Exception as e:
        logger.error(f"Context request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")
