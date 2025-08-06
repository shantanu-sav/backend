import logging
from typing import Tuple, List
from app.utils.model_manager import ModelManager
from ..schemas.generate import GenerateRequest, GenerateResponse, AvailableModelsResponse

logger = logging.getLogger(__name__)


class ModelService:
    """Service layer for AI model operations."""
    
    def __init__(self):
        self.model_manager = ModelManager()
    
    async def generate_website(self, request: GenerateRequest) -> GenerateResponse:
        """Generate website content based on user prompt."""
        try:
            if request.use_fallback:
                content, model_used = self.model_manager.generate_with_fallback(
                    prompt=request.prompt,
                    preferred_model=request.model.value
                )
            else:
                content = self.model_manager.generate_content(
                    prompt=request.prompt,
                    model_type=request.model.value
                )
                model_used = request.model.value
            
            return GenerateResponse(
                success=True,
                content=content,
                model_used=model_used,
                message="Website generated successfully"
            )
        
        except ValueError as e:
            logger.error(f"Validation error in generate_website: {e}")
            return GenerateResponse(
                success=False,
                content="",
                model_used="",
                message=f"Invalid request: {str(e)}"
            )
        
        except Exception as e:
            logger.error(f"Error in generate_website: {e}")
            return GenerateResponse(
                success=False,
                content="",
                model_used="",
                message=f"Generation failed: {str(e)}"
            )
    
    async def get_available_models(self) -> AvailableModelsResponse:
        """Get list of available AI models."""
        try:
            available_models = self.model_manager.get_available_models()
            return AvailableModelsResponse(
                available_models=available_models,
                total_count=len(available_models)
            )
        except Exception as e:
            logger.error(f"Error getting available models: {e}")
            return AvailableModelsResponse(
                available_models=[],
                total_count=0
            )


# Singleton instance
model_service = ModelService()
