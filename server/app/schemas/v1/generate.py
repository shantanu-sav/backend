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
    """Request schema for website generation and orchestration pipeline."""
    
    class Config:
        extra = "forbid"  # Strictly forbid any extra fields not defined in the schema
    
    prompt: str = Field(
        min_length=1,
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

    # ── Orchestration-specific fields (optional, ignored by /vibe/generate) ──
    agent_names: Optional[List[str]] = Field(
        default=None,
        description="Agents to run in orchestration pipeline. Order matters. Defaults to all.",
    )
    pipeline_name: Optional[str] = Field(
        default="full_pipeline",
        description="Orchestration pipeline name",
    )
    stop_on_failure: Optional[bool] = Field(
        default=True,
        description="Stop orchestration pipeline if an agent fails",
    )
    metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Extra metadata for orchestration pipeline",
    )
    last_event_id: Optional[str] = Field(
        default=None,
        description="Last received Redis Stream event ID for reconnect/resume.",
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