"""
User-related database models for federated authentication
"""
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, Enum as SQLEnum, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from enum import Enum
from .base import Base

# User quota constants
MAX_PROJECTS_PER_USER = 20
MAX_REQUESTS_PER_PROJECT = 100

class VibeRole(str, Enum):
    """Vibe Coder specific roles"""
    ADMIN = "admin"
    USER = "user"
    VIEWER = "viewer"


class UserStatus(str, Enum):
    """User account status"""
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"

class ParentStatus(str, Enum):
    """Parent account status"""
    PENDING_VERIFICATION = "pending_verification"
    DEACTIVATED_BY_USER = "deactivated_by_user"
    DEACTIVATED_BY_PARENT = "deactivated_by_parent"
    ACTIVE = "active"


class User(Base):
    """User model - synced from parent website authentication"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    
    # Parent website identifiers
    parent_user_id = Column(String(255), unique=True, index=True, nullable=False)
    parent_username = Column(String(255), nullable=False, index=True)
    parent_status = Column(SQLEnum(ParentStatus), default=ParentStatus.PENDING_VERIFICATION, nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    
    # Local profile data (can be customized for Vibe Coder)
    display_name = Column(String(255), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    bio = Column(Text, nullable=True)
    phone_number = Column(String(20), nullable=True)
    first_name = Column(String(255), nullable=True)
    last_name = Column(String(255), nullable=True)
    # Parent-provided role information
    parent_role = Column(String(50), nullable=True)  # Role from parent system
    
    # Vibe Coder specific permissions
    vibe_role = Column(SQLEnum(VibeRole), default=VibeRole.USER, nullable=False)
    vibe_permissions = Column(JSON, nullable=True)  # Specific Vibe permissions
    # Additional information stored as JSON
    additional_info = Column(JSON, nullable=True)
    # Status and sync tracking
    status = Column(SQLEnum(UserStatus), default=UserStatus.ACTIVE, nullable=False)
    is_verified = Column(Boolean, default=True, nullable=False)  # Verified through parent
    last_sync_at = Column(DateTime(timezone=True), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    
    # API usage tracking (Vibe-specific)
    api_requests_count = Column(Integer, default=0, nullable=False)
    api_requests_limit = Column(Integer, default=1000, nullable=False)  # Monthly limit
    
    # Relationships
    workspaces = relationship("Workspace", back_populates="owner", cascade="all, delete-orphan")
    workspace_memberships = relationship("WorkspaceMember", back_populates="user")
    projects = relationship("Project", back_populates="creator")
    knowledge_items = relationship("KnowledgeItem", back_populates="creator", foreign_keys="KnowledgeItem.creator_id")
    
    def __repr__(self):
        return f"<User(id={self.id}, parent_user_id='{self.parent_user_id}', email='{self.email}')>"
    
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
    
    def can_create_workspace(self) -> bool:
        """Check if user can create new workspaces"""
        # Admins can always create, users have limits
        if self.is_admin:
            return True
        return len(self.workspaces) < 5  # Example limit
    
    def has_api_quota(self) -> bool:
        """Check if user has remaining API quota"""
        return self.api_requests_count < self.api_requests_limit
