"""
Snapshot service models for capturing project states and history
"""
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, Enum as SQLEnum, JSON, BigInteger, Float
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy import event, Index
from enum import Enum
import uuid
import base64
from .base import Base


def generate_snapshot_uid():
    """
    Generate a collision-resistant unique ID using UUID4
    Creates an 8-character alphanumeric ID from UUID4 with extremely low collision probability
    """
    # Generate UUID4 and convert to base64, then extract alphanumeric characters
    uuid_bytes = uuid.uuid4().bytes
    # Convert to base64 and remove padding/special characters
    b64 = base64.urlsafe_b64encode(uuid_bytes).decode('ascii').rstrip('=' )
    # Take first 8 alphanumeric characters (lowercase letters and digits only)
    uid = ''.join(c.lower() for c in b64 if c.isalnum())[:8]
    
    # Fallback: if somehow we don't have 8 chars, use hex from UUID
    if len(uid) < 8:
        uid = uuid.uuid4().hex[:8]
    
    return uid

class SnapshotStatus(str, Enum):
    """Snapshot status"""
    CREATING = "creating"
    COMPLETED = "completed"
    FAILED = "failed"
    DELETED = "deleted"


class SnapshotTrigger(str, Enum):
    """What triggered the snapshot"""
    USER_ACTION = "user_action"
    SYSTEM_AUTO = "system_auto"
    DEPLOYMENT = "deployment"


class ProjectSnapshot(Base):
    """
    Comprehensive snapshot model for capturing complete project states
    """
    __tablename__ = "project_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    snapshot_uid = Column(String(8), unique=True, index=True, nullable=False)
    
    # Project references
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    project_uid = Column(String(6), nullable=False, index=True)  # Denormalized for quick access
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False, index=True)
    
    # Snapshot metadata
    snapshot_name = Column(String(255), nullable=False)
    status = Column(SQLEnum(SnapshotStatus), default=SnapshotStatus.CREATING, nullable=False)
    trigger = Column(SQLEnum(SnapshotTrigger), default=SnapshotTrigger.USER_ACTION, nullable=False)
    
    # Content snapshots - Core data for restore
    chat_history = Column(JSON, nullable=True)    # Complete chat history at time of snapshot
    context = Column(JSON, nullable=True)         # Memory context and conversation state
    
    # Visual snapshot
    thumbnail_base64 = Column(Text, nullable=True)  # Base64 encoded thumbnail from project

    # Git information - Essential tracking
    git_branch = Column(String(255), nullable=True)
    git_commit_hash = Column(String(40), nullable=True)  # SHA-1 hash
    
    # Restore support
    is_restorable = Column(Boolean, default=True, nullable=False)  # Can this snapshot be restored?
    restore_count = Column(Integer, default=0, nullable=False)     # Track restore usage
    
    # User and timing
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    project = relationship("Project", foreign_keys=[project_id])
    workspace = relationship("Workspace")
    created_by = relationship("User")
    
    # Indexes for better performance
    __table_args__ = (
        Index('idx_project_snapshots_project_created', 'project_id', 'created_at'),
        Index('idx_project_snapshots_workspace_status', 'workspace_id', 'status'),
        Index('idx_project_snapshots_git_branch', 'project_id', 'git_branch'),
    )

    def __repr__(self):
        return f"<ProjectSnapshot(id={self.id}, snapshot_uid='{self.snapshot_uid}', name='{self.snapshot_name}', project_id={self.project_id}, thumbnail={self.thumbnail_base64 })>"


class SnapshotRestore(Base):
    """
    Simple audit log for snapshot restore operations
    """
    __tablename__ = "snapshot_restores"

    id = Column(Integer, primary_key=True, index=True)
    
    # Restore details
    snapshot_id = Column(Integer, ForeignKey("project_snapshots.id"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    restored_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    # Restore metadata
    is_successful = Column(Boolean, nullable=False, default=False)
    error_message = Column(Text, nullable=True)
    
    # Timing
    restored_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    snapshot = relationship("ProjectSnapshot")
    project = relationship("Project")
    restored_by = relationship("User")
    
    def __repr__(self):
        return f"<SnapshotRestore(id={self.id}, snapshot_id={self.snapshot_id}, successful={self.is_successful})>"


# Event listener to auto-generate snapshot_uid before insert with retry logic
@event.listens_for(ProjectSnapshot, 'before_insert')
def generate_snapshot_uid_before_insert(mapper, connection, target):
    """
    Auto-generate snapshot_uid if not set
    Uses UUID-based generation with database constraint handling for rare collisions
    """
    if not target.snapshot_uid:
        # Generate UUID-based ID (extremely low collision probability)
        target.snapshot_uid = generate_snapshot_uid()
        
        # Note: If a collision occurs (extremely rare with UUID4),
        # the database UNIQUE constraint will raise an IntegrityError,
        # which should be caught and retried at the application level
        # This is more efficient than pre-checking with queries