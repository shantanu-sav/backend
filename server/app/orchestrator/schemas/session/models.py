"""
Session Schemas
===============

Schemas for session creation, status tracking, and API responses.
"""

from __future__ import annotations

from typing import Any, Dict, List
from pydantic import BaseModel, Field

from ..common.enums import PipelineStateEnum


class OrchestratorSessionCreate(BaseModel):
    """Request body for creating a new orchestrator session."""
    project_uid: str
    user_id: int
    prompt: str
    pipeline_name: str = Field(default="default", description="Which pipeline to run")
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OrchestratorSessionResponse(BaseModel):
    """Response returned after creating a session."""
    session_id: str
    project_uid: str
    pipeline_name: str
    state: PipelineStateEnum
    stream_url: str
    status_url: str


class OrchestratorStatusResponse(BaseModel):
    """Response for session status polling."""
    session_id: str
    project_uid: str
    pipeline_name: str
    state: PipelineStateEnum
    current_agent: str | None = None
    progress_pct: int = 0
    agent_results: List[Any] = Field(default_factory=list)  # List[AgentResult] - circular import
    error: str | None = None
    started_at: float | None = None
    duration_ms: float | None = None
