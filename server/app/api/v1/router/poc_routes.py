from fastapi import APIRouter, Depends, HTTPException, status
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from ..services.model_service import model_service
from ..services.streaming_service import StreamingService
from ..schemas.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)
import logging
import uuid

from app.core.exceptions import AppException
from app.data.dummy.poc_questions import QUESTIONS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()


# @router.post("/getcontext", response_model=GenerateResponse)
# async def generate_cone(
#     request: GenerateRequest, current_user: dict = Depends(verify_token)
# ):
#     """
#     Generate website content using AI models.

#     - **prompt**: Description of the website to generate
#     - **model**: AI model to use (openai, claude)
#     - **use_fallback**: Whether to use fallback models if primary fails
#     """
#     logger.info(
#         f"User {current_user['username']} requesting website generation with {request.model}"
#     )

#     response = await model_service.generate_website(request)

#     if not response.success:
#         logger.error(
#             f"Generation failed for user {current_user['username']}: {response.message}"
#         )
#         raise HTTPException(
#             status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
#         )

#     logger.info(
#         f"Successfully generated website for user {current_user['username']} using {response.model_used}"
#     )
#     return response




@router.post("/gencontext")
async def generate_website_context(
    request: GenerateRequest,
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
        
        # Simple session_id based on project_id for consistency
        session_id = final_project_id
        
        # Get chat mode
        isChat = request.isChat
        
        # Log clean info
        cache_status = "cached" if (project_id or request.project_id) else "new"
        mode = "Chat" if isChat else "Implementation"
        logger.info(f"Stream: {current_user.get('username')} | {mode} | Project: {final_project_id} ({cache_status})")
        
        return QUESTIONS  # Temporary return for testing
        
    except Exception as e:
        logger.error(f"Context request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")
