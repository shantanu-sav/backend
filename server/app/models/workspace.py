"""
Workspace-related database models
"""
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, Enum as SQLEnum, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from enum import Enum
from .base import Base


class WorkspaceType(str, Enum):
    """Types of workspaces"""
    PERSONAL = "personal"
    TEAM = "team"
    ORGANIZATION = "organization"


class WorkspaceStatus(str, Enum):
    """Workspace status"""
    ACTIVE = "active"
    ARCHIVED = "archived"
    SUSPENDED = "suspended"


class MemberRole(str, Enum):
    """Member roles within a workspace"""
    OWNER = "owner"
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class Workspace(Base):
    """Workspace model for organizing projects and collaboration"""
    __tablename__ = "workspaces"

    id = Column(Integer, primary_key=True, index=True)
    
    # Basic information
    name = Column(String(255), nullable=False, index=True)
    slug = Column(String(100), unique=True, index=True, nullable=False)
    description = Column(Text, nullable=True)
    
    # Settings
    workspace_type = Column(SQLEnum(WorkspaceType), default=WorkspaceType.PERSONAL, nullable=False)
    status = Column(SQLEnum(WorkspaceStatus), default=WorkspaceStatus.ACTIVE, nullable=False)
    is_public = Column(Boolean, default=False, nullable=False)
    
    # Configuration
    settings = Column(JSON, nullable=True)  # Workspace-specific settings
    
    # Ownership
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    owner = relationship("User", back_populates="workspaces")
    members = relationship("WorkspaceMember", back_populates="workspace", cascade="all, delete-orphan")
    projects = relationship("Project", back_populates="workspace", cascade="all, delete-orphan")
    knowledge_items = relationship("KnowledgeItem", back_populates="workspace")
    jobs = relationship("Job", back_populates="workspace")
    
    def __repr__(self):
        return f"<Workspace(id={self.id}, name='{self.name}', slug='{self.slug}')>"


class WorkspaceMember(Base):
    """Association table for workspace membership with roles"""
    __tablename__ = "workspace_members"

    id = Column(Integer, primary_key=True, index=True)
    
    # Foreign keys
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Member information
    role = Column(SQLEnum(MemberRole), default=MemberRole.VIEWER, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    
    # Timestamps
    joined_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    workspace = relationship("Workspace", back_populates="members")
    user = relationship("User", back_populates="workspace_memberships")
    
    def __repr__(self):
        return f"<WorkspaceMember(workspace_id={self.workspace_id}, user_id={self.user_id}, role='{self.role}')>"


class WorkspaceInvitation(Base):
    """Invitations to join workspaces"""
    __tablename__ = "workspace_invitations"

    id = Column(Integer, primary_key=True, index=True)
    
    # Invitation details
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    role = Column(SQLEnum(MemberRole), default=MemberRole.VIEWER, nullable=False)
    
    # Invitation metadata
    invited_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    token = Column(String(255), unique=True, nullable=False, index=True)
    
    # Status
    is_accepted = Column(Boolean, default=False, nullable=False)
    is_expired = Column(Boolean, default=False, nullable=False)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationships
    workspace = relationship("Workspace")
    invited_by = relationship("User", foreign_keys=[invited_by_id])
    
    def __repr__(self):
        return f"<WorkspaceInvitation(id={self.id}, email='{self.email}', workspace_id={self.workspace_id})>"
