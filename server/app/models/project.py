"""
Project-related database models
"""
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, Enum as SQLEnum, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy import event
from enum import Enum
import random
import string
from .base import Base


def generate_project_uid():
    """Generate a 6-digit alphanumeric unique ID for project"""
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6)).lower()


class ProjectType(str, Enum):
    """Types of projects"""
    WEBSITE = "website"
    LANDING_PAGE = "landing_page"
    BLOG = "blog"
    ECOMMERCE = "ecommerce"
    PORTFOLIO = "portfolio"
    CUSTOM = "custom"


class ProjectStatus(str, Enum):
    """Project status"""
    DRAFT = "draft"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class GenerationStatus(str, Enum):
    """Generation request status"""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Project(Base):
    """Project model for organizing website generation projects"""
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True)
    project_uid = Column(String(6), unique=True, index=True, nullable=False)  # 6-digit alphanumeric unique ID
    
    # Basic information
    name = Column(String(255), nullable=False, index=True)
    slug = Column(String(100), nullable=False, index=True)  # Unique within workspace
    description = Column(Text, nullable=True)

    # URLs and deployment
    preview_url = Column(String(500), nullable=True)
    backend_preview_url = Column(String(500), nullable=True)  # Fly.io backend preview URL
    backend_prod_url = Column(String(500), nullable=True)  # Fly.io backend production URL
    # production_url = Column(String(500), nullable=True)
    
    # Default deployment reference
    deployment_id = Column(Integer, ForeignKey("deployments.id"), nullable=True)
    # Visual
    thumbnail_base64 = Column(Text, nullable=True)

    # Project configuration
    project_type = Column(SQLEnum(ProjectType), default=ProjectType.WEBSITE, nullable=False)
    status = Column(SQLEnum(ProjectStatus), default=ProjectStatus.DRAFT, nullable=False)
    
    # Content
    original_prompt = Column(Text, nullable=True)
    current_content = Column(Text, nullable=True)  # Latest generated content
    project_summary = Column(Text, nullable=True)  # AI-generated 3-5 line project summary
    
    # Metadata
    tags = Column(JSON, nullable=True)  # List of tags
    domains = Column(JSON, nullable=True)  # AI-generated domain names list
    project_metadata = Column(JSON, nullable=True)  # Project-specific metadata
    
    # Ownership and workspace
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Publishing
    is_published = Column(Boolean, default=False, nullable=False)
    published_url = Column(String(500), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    published_at = Column(DateTime(timezone=True), nullable=True)
    
    # Soft delete flag
    is_deleted = Column(Boolean, default=False, nullable=False)  # Soft delete boolean flag
    
    # Request tracking for quota limits
    requests_count = Column(Integer, default=0, nullable=False)  # Track generation requests
    
    # Idempotency key for request deduplication (added for stateless operations)
    idempotency_key = Column(String(255), nullable=True, index=True)
    
    # Development mode flag
    dev_mode = Column(Boolean, default=False, nullable=True)  # Enable backend/database features
    
    # Relationships
    workspace = relationship("Workspace", back_populates="projects")
    creator = relationship("User", back_populates="projects")
    generations = relationship("ProjectGeneration", back_populates="project", cascade="all, delete-orphan")
    versions = relationship("ProjectVersion", back_populates="project", cascade="all, delete-orphan")
    files_uploads = relationship("FileUpload", back_populates="project", cascade="all, delete-orphan")
    deployments = relationship("Deployment", foreign_keys="Deployment.project_id", back_populates="project", cascade="all, delete-orphan")
    deployment = relationship("Deployment", foreign_keys=[deployment_id])
    jobs = relationship("Job", back_populates="project")

    def __repr__(self):
        return f"<Project(id={self.id}, project_uid='{self.project_uid}', name='{self.name}', workspace_id={self.workspace_id}, status='{self.status}',thumbnail_base64='{self.thumbnail_base64}')>"


# Event listener to auto-generate project_uid before insert
@event.listens_for(Project, 'before_insert')
def generate_project_uid_before_insert(mapper, connection, target):
    """Auto-generate project_uid if not set"""
    if not target.project_uid:
        from sqlalchemy import text
        # Keep trying until we get a unique ID
        while True:
            uid = generate_project_uid()
            # Check if this UID already exists
            result = connection.execute(
                text(f"SELECT COUNT(*) FROM {Project.__tablename__} WHERE project_uid = :uid"),
                {"uid": uid}
            ).scalar()
            if result == 0:
                target.project_uid = uid
                break


class ProjectGeneration(Base):
    """Track individual generation requests for a project"""
    __tablename__ = "project_generations"

    id = Column(Integer, primary_key=True, index=True)
    
    # Project reference
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    
    # Generation details
    prompt = Column(Text, nullable=False)
    model_used = Column(String(50), nullable=False)
    status = Column(SQLEnum(GenerationStatus), default=GenerationStatus.PENDING, nullable=False)
    
    # Results
    generated_content = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    
    # Metadata
    generation_metadata = Column(JSON, nullable=True)  # Model params, tokens used, etc.
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationships
    project = relationship("Project", back_populates="generations")
    
    def __repr__(self):
        return f"<ProjectGeneration(id={self.id}, project_id={self.project_id}, status='{self.status}')>"


class ProjectVersion(Base):
    """Version control for project content"""
    __tablename__ = "project_versions"

    id = Column(Integer, primary_key=True, index=True)
    
    # Version information
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    version_number = Column(Integer, nullable=False)
    version_name = Column(String(100), nullable=True)
    
    # Content
    content = Column(Text, nullable=False)
    changelog = Column(Text, nullable=True)
    
    # Metadata
    is_current = Column(Boolean, default=False, nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    project = relationship("Project", back_populates="versions")
    created_by = relationship("User")
    
    def __repr__(self):
        return f"<ProjectVersion(id={self.id}, project_id={self.project_id}, version={self.version_number})>"
