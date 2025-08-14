from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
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

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()


@router.post("/generate", response_model=GenerateResponse)
async def generate_website(
    request: GenerateRequest, current_user: dict = Depends(verify_token)
):
    """
    Generate website content using AI models.

    - **prompt**: Description of the website to generate
    - **model**: AI model to use (openai, claude)
    - **use_fallback**: Whether to use fallback models if primary fails
    """
    logger.info(
        f"User {current_user['username']} requesting website generation with {request.model}"
    )

    response = await model_service.generate_website(request)

    if not response.success:
        logger.error(
            f"Generation failed for user {current_user['username']}: {response.message}"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    logger.info(
        f"Successfully generated website for user {current_user['username']} using {response.model_used}"
    )
    return response


@router.get("/models", response_model=AvailableModelsResponse)
async def get_available_models(current_user: dict = Depends(verify_token)):
    """Get list of available AI models."""
    logger.info(
        "Available models requested", extra={"user_id": current_user["username"]}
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
    request: GenerateRequest, current_user: dict = Depends(verify_token)
):
    """
    Generate and preview website content directly as HTML.
    """
    logger.info(f"User {current_user['username']} requesting website preview")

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
    current_user: dict = Depends(verify_token)
):
    """Bolt.diy style efficient streaming endpoint"""
    
    try:
        if not request.prompt.strip():
            raise AppException(400, "Prompt required", "MISSING_PROMPT")
        
        # Generate project ID for this generation
        project_id = str(uuid.uuid4())[:8]
        
        # Log generation start
        logger.info(f"Stream started: {current_user.get('username')} | {request.model} | Project: {project_id}")
        
        return StreamingResponse(
            StreamingService.generate_sse_events(
                request.prompt.strip(), 
                current_user.get("user_id"), 
                request.model.lower(),
                project_id
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*"
            }
        )
        
    except Exception as e:
        logger.error(f"Stream request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")