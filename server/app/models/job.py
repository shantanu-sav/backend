"""
Job model for tracking background tasks with checkpoint-based execution.
"""
from sqlalchemy import Column, Integer, String, DateTime, Text, ForeignKey, Enum as SQLEnum, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from enum import Enum
from .base import Base


class JobType(str, Enum):
    """Types of jobs"""
    CONTEXT = "context"
    GENERATION = "generation"


class JobStatus(str, Enum):
    """Overall job status"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CheckpointStatus(str, Enum):
    """Status of current checkpoint"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Job(Base):
    """Job model for tracking background tasks with checkpoints"""
    __tablename__ = "jobs"

    # Primary key
    id = Column(Integer, primary_key=True, index=True)
    
    # ARQ job tracking
    arq_job_id = Column(String(255), nullable=True, index=True)  # ARQ job ID for queue tracking
    arq_queue_name = Column(String(100), nullable=True)  # Queue name (e.g., "arq:context", "arq:generation")
    
    # Job identification
    job_type = Column(SQLEnum(JobType), nullable=False, index=True)
    job_name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    
    # Job status
    job_status = Column(SQLEnum(JobStatus), default=JobStatus.PENDING, nullable=False, index=True)
    
    # Checkpoint tracking
    current_checkpoint = Column(String(255), nullable=True)
    checkpoint_status = Column(SQLEnum(CheckpointStatus), default=CheckpointStatus.PENDING, nullable=False, index=True)
    completed_checkpoints = Column(Integer, default=0)
    failed_checkpoints = Column(Integer, default=0)
    checkpoints_history = Column(JSON, default=list)  # Array of checkpoint execution records
    
    # Foreign keys - Links to other entities
    context_history_id = Column(Integer, ForeignKey("context_history.id"), nullable=True, index=True)
    chat_history_id = Column(Integer, ForeignKey("chat_history.id"), nullable=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    
    # Data storage
    input_data = Column(JSON, nullable=True)  # Job input parameters
    output_data = Column(JSON, nullable=True)  # Job results
    error_message = Column(Text, nullable=True)  # Error details if failed
    
    # Timestamps
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User", back_populates="jobs")
    project = relationship("Project", back_populates="jobs")
    workspace = relationship("Workspace", back_populates="jobs")
    context_history = relationship("ContextHistory", back_populates="jobs")
    chat_history = relationship("ChatHistory", back_populates="jobs")

    def __repr__(self):
        return f"<Job(id={self.id}, type={self.job_type}, status={self.job_status}, name={self.job_name})>"
