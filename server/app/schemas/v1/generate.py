from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from enum import Enum
from app.core.config import settings

MAX_LENGTH = 1000  # Max 1000 words (~8000 characters)

class ModelType(str, Enum):
    """Available AI model types."""
    OPENAI = "openai"
    CLAUDE = "claude"


class GenerateRequest(BaseModel):
    """Request schema for website generation."""
    
    class Config:
        extra = "forbid"  # Strictly forbid any extra fields not defined in the schema
    
    prompt: str = Field(
        ..., 
        min_length=1, 
        max_length=MAX_LENGTH,  # Max 1000 words (~8000 characters)
        description="Description of the website to generate (max 1000 words or ~8000 characters)"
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

    @validator('prompt')
    def validate_prompt(cls, v):
        if not v.strip():
            raise ValueError('Prompt cannot be empty or contain only whitespace')
        
        # Check word count (max 1000 words)
        word_count = len(v.split())
        if word_count > MAX_LENGTH:
            raise ValueError(f'Prompt too long: {word_count} words. Maximum allowed is {MAX_LENGTH} words.')
        return v.strip()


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