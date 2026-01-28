"""
Deployment-related database models
"""
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, Enum as SQLEnum, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from enum import Enum
from .base import Base


class DeploymentStatus(str, Enum):
    """Deployment status"""
    PENDING = "pending"
    BUILDING = "building"
    DEPLOYED = "deployed"
    FAILED = "failed"
    INACTIVE = "inactive"


class DeploymentType(str, Enum):
    """Deployment environment type"""
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class Deployment(Base):
    """Deployment model for managing project deployments and Git integration"""
    __tablename__ = "deployments"

    id = Column(Integer, primary_key=True, index=True)
    
    # Project reference
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    
    # Environment and status
    deployment_type = Column(SQLEnum(DeploymentType), default=DeploymentType.DEVELOPMENT, nullable=False)
    status = Column(SQLEnum(DeploymentStatus), default=DeploymentStatus.PENDING, nullable=False)
    
    # Connection strings
    dev_connection_string = Column(String(1000), nullable=True)
    prod_connection_string = Column(String(1000), nullable=True)
    
    # Git integration (moved from projects table)
    github_repo_url = Column(String(500), nullable=True)
    git_status = Column(String(50), nullable=True)
    last_commit_hash = Column(String(40), nullable=True)
    last_commit_message = Column(Text, nullable=True)
    
    # Deployment URLs
    prod_url = Column(String(500), nullable=True)
    preview_url = Column(String(500), nullable=True)
    backend_preview_url = Column(String(500), nullable=True)  # Fly.io backend preview URL
    backend_prod_url = Column(String(500), nullable=True)  # Fly.io backend production URL
    
    # Database connection strings (additional columns from migration)
    db_conn_dev_string = Column(String(500), nullable=True)
    db_conn_prod_string = Column(String(500), nullable=True)
    
    # Build information
    build_logs = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    
    # Metadata
    deployment_config = Column(Text, nullable=True)  # JSON string for deployment configuration
    deployment_metadata = Column(JSON, nullable=True)  # Additional metadata as JSON
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    deployed_at = Column(DateTime(timezone=True), nullable=True)
    last_build_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationships
    project = relationship("Project", foreign_keys=[project_id], back_populates="deployments")

    def __repr__(self):
        return f"<Deployment(id={self.id}, project_id={self.project_id}, type='{self.deployment_type}', status='{self.status}')>"