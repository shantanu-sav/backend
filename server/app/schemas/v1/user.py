"""
Pydantic schemas for user-related API endpoints
"""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, validator
from datetime import datetime
from enum import Enum

from app.models.user import VibeRole, UserStatus


class UserBase(BaseModel):
    """Base user schema with common fields"""
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    bio: Optional[str] = None
    vibe_role: VibeRole = VibeRole.USER
    vibe_permissions: Optional[Dict[str, Any]] = None


class UserCreate(UserBase):
    """Schema for creating a new user"""
    parent_user_id: str = Field(..., description="Parent website user ID")
    parent_username: str = Field(..., description="Username from parent system")
    email: str = Field(..., description="User email address")
    parent_role: Optional[str] = None

class InitializeUser(UserCreate):
    project_prompt: str = Field(...,  min_length=1, 
        max_length=8000,  # Max characters allowed
        description="Prompt to initialize project")


class UserUpdate(BaseModel):
    """Schema for updating user information"""
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    bio: Optional[str] = None
    vibe_role: Optional[VibeRole] = None
    vibe_permissions: Optional[Dict[str, Any]] = None
    status: Optional[UserStatus] = None


class UserProfile(BaseModel):
    """Schema for user profile updates"""
    display_name: Optional[str] = Field(None, max_length=255)
    bio: Optional[str] = Field(None, max_length=1000)
    avatar_url: Optional[str] = Field(None, max_length=500)


class UserResponse(BaseModel):
    """Schema for user response"""
    id: int
    parent_user_id: str
    parent_username: str
    email: str
    display_name: Optional[str]
    avatar_url: Optional[str]
    bio: Optional[str]
    parent_role: Optional[str]
    vibe_role: VibeRole
    vibe_permissions: Optional[Dict[str, Any]]
    status: UserStatus
    is_verified: bool
    last_sync_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    last_login_at: Optional[datetime]
    api_requests_count: int
    api_requests_limit: int
    
    class Config:
        from_attributes = True
    
    @property
    def effective_role(self) -> str:
        """Get the effective role (parent role takes precedence for admin)"""
        if self.parent_role in ['admin', 'super_admin', 'administrator']:
            return 'admin'
        return self.vibe_role.value
    
    @property
    def is_admin(self) -> bool:
        return self.effective_role == 'admin'
    
    @property
    def is_active(self) -> bool:
        return self.status == UserStatus.ACTIVE
    
    @property
    def username(self) -> str:
        """Provide username compatibility"""
        return self.parent_username


class UserSummary(BaseModel):
    """Schema for user summary (limited info)"""
    id: int
    parent_username: str
    display_name: Optional[str]
    avatar_url: Optional[str]
    vibe_role: VibeRole
    
    class Config:
        from_attributes = True


class UserList(BaseModel):
    """Schema for paginated user list"""
    users: List[UserResponse]
    total: int
    page: int
    size: int
    pages: int


class UserFilter(BaseModel):
    """Schema for filtering users"""
    search: Optional[str] = Field(None, description="Search in display_name, username, email")
    status: Optional[UserStatus] = None
    vibe_role: Optional[VibeRole] = None
    is_admin: Optional[bool] = None
    page: int = Field(1, ge=1, description="Page number")
    size: int = Field(10, ge=1, le=100, description="Page size")


class UserUsage(BaseModel):
    """Schema for user API usage"""
    user_id: int
    username: str
    api_requests_count: int
    api_requests_limit: int
    usage_percentage: float
    has_quota: bool
    last_reset: Optional[datetime] = None
