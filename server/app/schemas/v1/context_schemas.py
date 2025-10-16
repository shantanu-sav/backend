from pydantic import BaseModel, Field, validator
from typing import Optional

# Constants for validation limits
MAX_CHARACTERS_LIMIT = 8000  # Maximum characters allowed
PROJECT_UID_MAX_LENGTH = 50
MAX_CHARACTERS_QUESTIONS = 8000  # Maximum characters allowed for questions
class ContextGenerationRequest(BaseModel):
    """Request schema for generating business context and follow-up questions"""
    
    prompt: str = Field(
        ...,
        description="Business description or prompt for context generation",
        min_length=0,
        max_length=MAX_CHARACTERS_LIMIT,
        example="I want to build a website for a local restaurant in Chicago"
    )

    project_uid: str = Field(
        None,
        description="Optional project UID for session management",
        max_length=PROJECT_UID_MAX_LENGTH,
        example="ABC123XY"
    )
    
    isqa: bool = Field(
        default=False,
        description="Whether this is a question generation request",
        example=False
    )

    qa: Optional[str] = Field(
        None,
        description=f"Optional QA context for question generation (max {MAX_CHARACTERS_QUESTIONS} ~8000 characters)",
        max_length=MAX_CHARACTERS_QUESTIONS,
        example={"questions": ["What is the restaurant's cuisine?", "What is the target audience?"]}
    )

    class Config:
        extra = "forbid"  # This prevents any additional parameters from being accepted

class ContextGenerationResponse(BaseModel):
    """Response schema for context generation"""
    
    success: bool = Field(
        ...,
        description="Whether the operation was successful"
    )
    
    project_id: str = Field(
        ...,
        description="Project ID for this context generation session"
    )
    
    questions: dict = Field(
        ...,
        description="Generated follow-up questions in JSON format"
    )
    
    message: str = Field(
        ...,
        description="Status message"
    )
    
    type: str = Field(
        ...,
        description="Type of response (business_context, fallback, etc.)"
    )