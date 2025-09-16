"""
Workspace API schemas for request/response validation
"""
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from app.models.workspace import WorkspaceType, WorkspaceStatus, MemberRole


class WorkspaceBase(BaseModel):
    """Base workspace schema with common fields"""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    workspace_type: WorkspaceType = WorkspaceType.PERSONAL
    is_public: bool = False
    settings: Optional[Dict[str, Any]] = None


class WorkspaceCreate(WorkspaceBase):
    """Schema for creating a new workspace"""
    slug: Optional[str] = Field(None, min_length=3, max_length=100, pattern="^[a-zA-Z0-9_-]+$")
    
    @validator('slug', pre=True, always=True)
    def generate_slug(cls, v, values):
        if not v and 'name' in values:
            # Generate slug from name if not provided
            return values['name'].lower().replace(' ', '-').replace('_', '-')
        return v


class WorkspaceUpdate(BaseModel):
    """Schema for updating workspace information"""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    workspace_type: Optional[WorkspaceType] = None
    status: Optional[WorkspaceStatus] = None
    is_public: Optional[bool] = None
    settings: Optional[Dict[str, Any]] = None


class WorkspaceResponse(WorkspaceBase):
    """Schema for workspace response"""
    id: int
    slug: str
    status: WorkspaceStatus
    owner_id: int
    created_at: datetime
    updated_at: datetime
    
    # Relationships
    owner_username: Optional[str] = None
    member_count: Optional[int] = None
    project_count: Optional[int] = None

    class Config:
        from_attributes = True


class WorkspaceList(BaseModel):
    """Schema for paginated workspace list"""
    workspaces: List[WorkspaceResponse]
    total: int
    page: int
    size: int
    pages: int


class WorkspaceFilter(BaseModel):
    """Schema for filtering workspaces"""
    search: Optional[str] = Field(None, description="Search in name, description")
    workspace_type: Optional[WorkspaceType] = None
    status: Optional[WorkspaceStatus] = None
    owner_id: Optional[int] = None
    is_public: Optional[bool] = None
    page: int = Field(1, ge=1, description="Page number")
    size: int = Field(10, ge=1, le=100, description="Page size")


# Workspace Member Schemas
class WorkspaceMemberBase(BaseModel):
    """Base workspace member schema"""
    role: MemberRole = MemberRole.VIEWER


class WorkspaceMemberCreate(WorkspaceMemberBase):
    """Schema for adding a new member"""
    user_id: int


class WorkspaceMemberUpdate(BaseModel):
    """Schema for updating member information"""
    role: Optional[MemberRole] = None
    is_active: Optional[bool] = None


class WorkspaceMemberResponse(WorkspaceMemberBase):
    """Schema for workspace member response"""
    id: int
    workspace_id: int
    user_id: int
    is_active: bool
    joined_at: datetime
    updated_at: datetime
    
    # User information
    username: Optional[str] = None
    display_name: Optional[str] = None
    email: Optional[str] = None

    class Config:
        from_attributes = True


class WorkspaceMemberList(BaseModel):
    """Schema for workspace member list"""
    members: List[WorkspaceMemberResponse]
    total: int


# Workspace Invitation Schemas
class WorkspaceInvitationCreate(BaseModel):
    """Schema for creating workspace invitation"""
    email: str = Field(..., description="Email address to invite")
    role: MemberRole = MemberRole.VIEWER


class WorkspaceInvitationResponse(BaseModel):
    """Schema for workspace invitation response"""
    id: int
    workspace_id: int
    email: str
    role: MemberRole
    invited_by_id: int
    token: str
    is_accepted: bool
    is_expired: bool
    created_at: datetime
    expires_at: datetime
    accepted_at: Optional[datetime]
    
    class Config:
        from_attributes = True


class WorkspaceInvitationFilter(BaseModel):
    """Schema for filtering workspace invitations"""
    workspace_id: Optional[int] = None
    invited_user_id: Optional[int] = None
    status: Optional[str] = None
    page: int = Field(1, ge=1)
    size: int = Field(10, ge=1, le=100)
    
    # Related information
    workspace_name: Optional[str] = None
    invited_by_username: Optional[str] = None

    class Config:
        from_attributes = True


class WorkspaceInvitationList(BaseModel):
    """Schema for workspace invitation list"""
    invitations: List[WorkspaceInvitationResponse]
    total: int


# Workspace Summary for listings
class WorkspaceSummary(BaseModel):
    """Schema for workspace summary (limited info)"""
    id: int
    name: str
    slug: str
    workspace_type: WorkspaceType
    status: WorkspaceStatus
    is_public: bool
    owner_id: int
    created_at: datetime

    class Config:
        from_attributes = True
