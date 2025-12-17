"""
Pydantic schemas for session management and streaming.
"""

from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from enum import Enum


class SessionStatus(str, Enum):
    """Session status values"""
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class CheckpointStatus(str, Enum):
    """Checkpoint status for tracking generation phases"""
    PENDING = "pending"
    PROCESSING = "processing"
    RETRYING = "retrying"  # Status when retrying after failure
    COMPLETED = "completed"
    FAILED = "failed"


class SessionCreate(BaseModel):
    """Schema for creating a new session"""
    project_uid: str
    user_id: int
    workspace_id: int
    prompt: str
    is_chat: bool = False
    session_id: Optional[str] = None  # Override Redis key (e.g., "context_{project_uid}")
    current_phase: Optional[str] = None  # Track which phase: "context_generation" or "website_generation"
    current_step: Optional[str] = None  # Track current step within phase


class SessionData(BaseModel):
    """Schema for session stored in Redis"""
    project_uid: str
    status: SessionStatus
    user_id: int
    workspace_id: int
    job_id: Optional[str] = None
    created_at: float
    updated_at: float
    last_event_id: str = "0-0"
    progress: int = 0
    token_count: int = 0
    error: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    current_phase: Optional[str] = None  # Track which phase: "context_generation" or "website_generation"
    current_step: Optional[str] = None  # Track current step within phase
    
    @property
    def prompt(self) -> Optional[str]:
        """Get prompt from metadata"""
        return self.metadata.get("prompt")


class SessionResponse(BaseModel):
    """API response for session creation"""
    project_uid: str
    status: SessionStatus
    created_at: str
    stream_url: str
    status_url: str


class SessionStatusResponse(BaseModel):
    """API response for session status check"""
    project_uid: str
    status: SessionStatus
    progress: int
    workspace_id: int
    created_at: str
    updated_at: str
    last_event_id: str
    token_count: int
    error: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
