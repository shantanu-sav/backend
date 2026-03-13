import logging
from app.utils.model_manager import ModelManager
from app.schemas.v1.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)

logger = logging.getLogger(__name__)


class ModelService:
    """Service layer for AI model operations."""

    def __init__(self):
        try:
            self.model_manager = ModelManager()
            available_models = self.model_manager.get_available_models()
            logger.info(f"ModelService initialized with models: {available_models}")
            if not available_models:
                logger.warning("No AI models are available for content generation")
        except Exception as e:
            logger.error(f"Failed to initialize ModelManager: {e}")
            self.model_manager = None

    async def generate_website(self, request: GenerateRequest) -> GenerateResponse:
        """Generate website content based on user prompt."""
        if not self.model_manager:
            return GenerateResponse(
                success=False,
                content="",
                model_used="",
                message="AI model manager not initialized",
                code=500,
            )

        try:
            # Check if any models are available
            available_models = self.model_manager.get_available_models()
            if not available_models:
                return GenerateResponse(
                    success=False,
                    content="",
                    model_used="",
                    message="No AI models are configured or available",
                    code=503,
                )

            if request.use_fallback:
                # Use hardcoded preferred model for fallback
                content, model_used, _metadata = self.model_manager.generate_with_fallback(
                    prompt=request.prompt,
                    preferred_model="claude",  # Hardcoded preferred model
                )
            else:
                if request.model is None:
                    return GenerateResponse(
                        success=False,
                        content="",
                        model_used="",
                        message="Model type is required when not using fallback",
                        code=400,
                    )
                content, _metadata = self.model_manager.generate_content(
                    prompt=request.prompt, model_type=request.model.value
                )
                model_used = request.model.value

            return GenerateResponse(
                success=True,
                content=content,
                model_used=model_used,
                message="Website generated successfully",
                code=200,
            )

        except ValueError as e:
            logger.error(f"Validation error in generate_website: {e}")
            return GenerateResponse(
                success=False,
                content="",
                model_used="",
                message=f"Invalid request: {str(e)}",
                code=400,
            )

        except Exception as e:
            logger.error(f"Error in generate_website: {e}")
            return GenerateResponse(
                success=False,
                content="",
                model_used="",
                message=f"Generation failed: {str(e)}",
                code=500,
            )

    async def get_available_models(self) -> AvailableModelsResponse:
        """Get list of available AI models."""
        try:
            available_models = self.model_manager.get_available_models()
            return AvailableModelsResponse(
                available_models=available_models, total_count=len(available_models)
            )
        except Exception as e:
            logger.error(f"Error getting available models: {e}")
            return AvailableModelsResponse(available_models=[], total_count=0)


# Singleton instance
model_service = ModelService()
