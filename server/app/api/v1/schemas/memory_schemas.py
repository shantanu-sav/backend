from pydantic import BaseModel
from typing import Dict, Any, Optional, List
from datetime import datetime

class PhaseMemoryStatus(BaseModel):
    has_content: bool
    content_length: int
    content_preview: str
    full_content: str

class ConversationSummary(BaseModel):
    total_messages: int
    has_history: bool

class MemoryStatusResponse(BaseModel):
    project_id: str
    timestamp: str
    requested_by: str
    phases: Dict[str, PhaseMemoryStatus]
    conversation_summary: ConversationSummary
    memory_stats: Dict[str, Any]
    status: str  # "active" or "empty"
    saved_to_file: Optional[str] = None

class ProjectMemoryStatus(BaseModel):
    project_id: str
    last_updated: str
    phases_active: Dict[str, bool]
    total_content_length: int
    status: str

class AllProjectsMemoryResponse(BaseModel):
    timestamp: str
    requested_by: str
    total_projects: int
    active_projects: int
    projects: List[ProjectMemoryStatus]
    memory_stats: Dict[str, Any]
    saved_to_file: Optional[str] = None
