from pydantic import BaseModel, Field
from typing import Optional

class ContextGenerationRequest(BaseModel):
    """Request schema for generating business context and follow-up questions"""
    
    prompt: str = Field(
        ...,
        description="Business description or prompt for context generation",
        min_length=10,
        max_length=2000,
        example="I want to build a website for a local restaurant in Chicago"
    )
    
    project_id: Optional[str] = Field(
        None,
        description="Optional project ID for session management",
        max_length=50,
        example="ABC123XY"
    )
    
    isqa: bool = Field(
        default=False,
        description="Whether this is a question generation request",
        example=False
    )

    qa: Optional[str] = Field(
        None,
        description="Optional QA context for question generation",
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