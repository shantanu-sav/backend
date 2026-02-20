"""
Project API schemas for request/response validation
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from app.models.project import ProjectType, ProjectStatus, GenerationStatus


class ProjectBase(BaseModel):
    """Base project schema with common fields"""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    project_type: ProjectType = ProjectType.WEBSITE
    original_prompt: Optional[str] = None
    tags: Optional[List[str]] = None
    project_metadata: Optional[Dict[str, Any]] = None


class ProjectCreate(ProjectBase):
    """Schema for creating a new project"""
    workspace_id: int = Field(..., description="Workspace ID where project will be created")
    prompt: Optional[str] = None  # Initial prompt for generation

class ProjectCreateInitialize(ProjectBase):
    """Schema for creating a new project"""
    name: Optional[str] = None
    workspace_id: int = Field(..., description="Workspace ID where project will be created")
    prompt: Optional[str] = None  # Initial prompt for generation


class ProjectUpdate(BaseModel):
    """Schema for updating project information"""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    project_type: Optional[ProjectType] = None
    status: Optional[ProjectStatus] = None
    original_prompt: Optional[str] = None
    current_content: Optional[str] = None
    project_summary: Optional[str] = None
    tags: Optional[List[str]] = None
    project_metadata: Optional[Dict[str, Any]] = None
    is_published: Optional[bool] = None
    published_url: Optional[str] = None
    thumbnail_base64: Optional[str] = None
    domains: Optional[List[str]] = None
    dev_mode: Optional[bool] = None
    dev_mode: Optional[bool] = None


class ProjectResponse(ProjectBase):
    """Schema for project response"""
    id: int
    slug: str
    status: ProjectStatus
    current_content: Optional[str]
    project_summary: Optional[str] = None
    workspace_id: int
    creator_id: int
    is_published: bool
    published_url: Optional[str]
    created_at: datetime
    updated_at: datetime
    published_at: Optional[datetime]
    project_uid: str
    thumbnail_base64: Optional[str] = None
    dev_mode: bool = False
    dev_mode: bool = False
    
    # Relationships
    workspace_name: Optional[str] = None
    creator_username: Optional[str] = None

    class Config:
        from_attributes = True


class ProjectList(BaseModel):
    """Schema for paginated project list"""
    projects: List[ProjectResponse]
    total: int
    page: int
    size: int
    pages: int


class ProjectFilter(BaseModel):
    """Schema for filtering projects"""
    search: Optional[str] = Field(None, description="Search in name, description")
    project_type: Optional[ProjectType] = None
    status: Optional[ProjectStatus] = None
    workspace_id: Optional[int] = None
    creator_id: Optional[int] = None
    is_published: Optional[bool] = None
    tags: Optional[List[str]] = None
    deployment_status: Optional[str] = Field(None, description="Filter by deployment status (pending, building, deployed, failed, inactive)")
    page: int = Field(1, ge=1, description="Page number")
    size: int = Field(10, ge=1, le=100, description="Page size")


# Project Generation Schemas
class ProjectGenerationBase(BaseModel):
    """Base project generation schema"""
    prompt: str = Field(..., min_length=1)
    model_used: str = Field(..., min_length=1)


class ProjectGenerationCreate(ProjectGenerationBase):
    """Schema for creating a new generation request"""
    project_id: int


class ProjectGenerationResponse(ProjectGenerationBase):
    """Schema for project generation response"""
    id: int
    project_id: int
    status: GenerationStatus
    generated_content: Optional[str]
    error_message: Optional[str]
    tokens_used: Optional[int]
    generation_time: Optional[float]
    created_at: datetime
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True


class ProjectGenerationList(BaseModel):
    """Schema for paginated generation list"""
    generations: List[ProjectGenerationResponse]
    total: int
    page: int
    size: int
    pages: int


# Project Summary for listings
class ProjectSummary(BaseModel):
    """Schema for project summary (limited info)"""
    id: int
    name: str
    slug: str
    project_type: ProjectType
    status: ProjectStatus
    workspace_id: int
    is_published: bool
    created_at: datetime
    updated_at: datetime
    thumbnail_base64: Optional[str] = None

    class Config:
        from_attributes = True

        
# Published Projects Schema
class PublishedProjectInfo(BaseModel):
    """Schema for published project information"""
    project_uid: str
    is_published: bool
    published_url: Optional[str]
    published_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class PublishedProjectsList(BaseModel):
    """Schema for list of published projects"""
    projects: List[PublishedProjectInfo]
    total: int


# Dev Mode Schemas
class DevModeUpdate(BaseModel):
    """Schema for updating dev mode status"""
    dev_mode: bool = Field(..., description="Enable or disable dev mode")


class DevModeResponse(BaseModel):
    """Schema for dev mode response"""
    project_uid: str
    dev_mode: bool
    message: str
    updated_at: datetime
