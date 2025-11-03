from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from enum import Enum
from app.core.config import settings

MAX_CHARACTERS = 8000  # Maximum characters allowed

class ModelType(str, Enum):
    """Available AI model types."""
    OPENAI = "openai"
    CLAUDE = "claude"


class GenerateRequest(BaseModel):
    """Request schema for website generation."""
    
    class Config:
        extra = "forbid"  # Strictly forbid any extra fields not defined in the schema
    
    prompt: str = Field(
        "", # revert the validation here(we removed it earlier for testing purposes)
        max_length=MAX_CHARACTERS,  # Max characters allowed
        description=f"Description of the website to generate (max ~{MAX_CHARACTERS} characters). Can be empty when resuming."
    )
    model: Optional[ModelType] = Field(ModelType.CLAUDE, description="AI model to use for generation")
    use_fallback: Optional[bool] = Field(True, description="Whether to use fallback models if primary fails")
    isChat: Optional[bool] = Field(False, description="Enable chat mode with conversation memory")
    project_uid: Optional[str] = Field(
        None, 
        description="Project UUID for continuity in chat mode"
    )

    selected_element: Optional[Dict[str, str]] = Field(
        None,
        description="Optional selected element for context generation"
    )

    files: List[str] = Field(
        default_factory=list,
        description="List of file paths to include in the generation context"
    )

    errors: Optional[dict] = Field(
        None, description="Error dict: {'message': str, 'retry_count': int}"
    )


class GenerateResponse(BaseModel):
    """Response schema for website generation."""

    success: bool
    content: str = Field(..., description="Generated HTML content")
    model_used: str = Field(..., description="AI model that was used")
    message: str = Field(..., description="Status message")
    code: int = Field(..., description="HTTP status code")


class AvailableModelsResponse(BaseModel):
    """Response schema for available models."""

    available_models: List[str]
    total_count: int
    model_info: Optional[Dict[str, Any]] = Field(
        None, description="Model configuration and fallback information"
    )