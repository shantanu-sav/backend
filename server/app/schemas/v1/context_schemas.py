from pydantic import BaseModel, Field, validator
from typing import Optional

# Constants for validation limits
MAX_WORDS_LIMIT = 1000
PROJECT_UID_MAX_LENGTH = 50
class ContextGenerationRequest(BaseModel):
    """Request schema for generating business context and follow-up questions"""
    
    prompt: str = Field(
        ...,
        description="Business description or prompt for context generation",
        min_length=0,
        max_length=MAX_WORDS_LIMIT,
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
        description=f"Optional QA context for question generation (max {MAX_WORDS_LIMIT} words or ~8000 characters)",
        max_length=MAX_WORDS_LIMIT,
        example={"questions": ["What is the restaurant's cuisine?", "What is the target audience?"]}
    )

    @validator('prompt')
    def validate_prompt(cls, v):
        if v is not None:
            # Check word count (max 1000 words)
            word_count = len(v.split())
            if word_count > MAX_WORDS_LIMIT:
                raise ValueError(f'Prompt too long: {word_count} words. Maximum allowed is {MAX_WORDS_LIMIT} words.')
            
        return v

    @validator('qa')
    def validate_qa(cls, v):
        if v is not None:
            qa_str = str(v)
            # Check word count (max 1000 words)
            word_count = len(qa_str.split())
            if word_count > MAX_WORDS_LIMIT:
                raise ValueError(f'QA content too long: {word_count} words. Maximum allowed is {MAX_WORDS_LIMIT} words.')        
        return v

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