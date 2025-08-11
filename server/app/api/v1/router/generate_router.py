from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from app.core.security import verify_token
from ..services.model_service import model_service
from ..schemas.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Website Generation"])


@router.post("/generate", response_model=GenerateResponse)
async def generate_website(
    request: GenerateRequest, current_user: dict = Depends(verify_token)
):
    """
    Generate website content using AI models.

    - **prompt**: Description of the website to generate
    - **model**: AI model to use (gemini, openai, claude)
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
    logger.info(f"User {current_user['username']} requesting available models")
    return await model_service.get_available_models()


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
