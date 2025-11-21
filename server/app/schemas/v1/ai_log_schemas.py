"""
Schemas for AI API Log endpoints
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


class AIProviderEnum(str, Enum):
    """AI Provider types"""
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    CLAUDE = "claude"


class PromptTypeEnum(str, Enum):
    """Types of prompts"""
    PROJECT_NAME_GENERATION = "project_name_generation"
    BUSINESS_CONTEXT_GENERATION = "business_context_generation"
    QUESTION_GENERATION = "question_generation"
    WEBSITE_GENERATION = "website_generation"
    CUSTOM_MODIFICATION = "custom_modification"
    GENERAL_QUERY = "general_query"


class AIAPILogResponse(BaseModel):
    """Response schema for a single AI API log entry"""
    
    id: int
    user_id: int
    project_uid: Optional[str]
    ai_provider: str
    model: str
    prompt_type: str
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: Optional[int]
    execution_seconds: float
    created_at: datetime
    
    class Config:
        from_attributes = True


class AIAPILogListResponse(BaseModel):
    """Response schema for list of AI API logs"""
    
    logs: List[AIAPILogResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class AIUsageStatsResponse(BaseModel):
    """Response schema for aggregated usage statistics"""
    
    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    total_execution_time: float
    average_execution_time: float
    average_tokens_per_call: float
    provider_breakdown: Dict[str, Any]
    prompt_type_breakdown: Dict[str, Any]


class ProjectUsageStatsResponse(BaseModel):
    """Response schema for project usage statistics"""
    
    project_uid: str
    total_calls: int
    total_tokens: int
    total_execution_time: float
    average_execution_time: float
    average_tokens_per_call: float


class AILogQueryParams(BaseModel):
    """Query parameters for filtering AI logs"""
    
    page: int = Field(default=1, ge=1, description="Page number")
    page_size: int = Field(default=50, ge=1, le=200, description="Number of items per page")
    start_date: Optional[datetime] = Field(None, description="Filter logs after this date")
    end_date: Optional[datetime] = Field(None, description="Filter logs before this date")
    provider: Optional[AIProviderEnum] = Field(None, description="Filter by AI provider")
    prompt_type: Optional[PromptTypeEnum] = Field(None, description="Filter by prompt type")
    project_uid: Optional[str] = Field(None, description="Filter by project UID")
