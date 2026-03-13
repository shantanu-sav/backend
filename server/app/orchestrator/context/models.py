"""
Pydantic Models for Orchestrator Context
==========================================

Data models for structured context that flows between orchestrator agents.

- ``PhaseContext``          — one agent's output for a single phase
- ``AgentContextSnapshot``  — all phases for a project (full picture)

These models enforce schema validation on read/write and provide
clean serialization for Redis (JSON) and Postgres storage.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PhaseContext(BaseModel):
    """
    Context output from a single agent / execution phase.

    Stored in Redis Hash (field = phase name, value = this model as JSON)
    and mirrored to Postgres via ContextHistoryService.

    Example::

        PhaseContext(
            phase="design",
            agent_name="architecture_agent",
            project_uid="proj_abc123",
            data={"layout": "hero-features-cta", "color_scheme": "modern"},
        )
    """

    phase: str = Field(..., description="Phase name (e.g. 'design', 'intent')")
    agent_name: str = Field(..., description="Agent that produced this context")
    project_uid: str = Field(..., description="Project identifier")
    data: Dict[str, Any] = Field(default_factory=dict, description="Actual context payload")
    trace_id: Optional[str] = Field(default=None, description="Trace ID for request tracking")
    session_id: Optional[str] = Field(default=None, description="Orchestrator session ID")
    created_at: float = Field(default_factory=time.time, description="Unix timestamp of creation")
    version: int = Field(default=1, description="Schema version for future migrations")

    class Config:
        json_schema_extra = {
            "example": {
                "phase": "design",
                "agent_name": "architecture_agent",
                "project_uid": "proj_abc123",
                "data": {"layout": "hero-features-cta"},
                "trace_id": "trc_1709000000_a1b2c3d4",
                "session_id": "orch_abc123",
                "created_at": 1709000000.0,
                "version": 1,
            }
        }


class AgentContextSnapshot(BaseModel):
    """
    All phase contexts for a project — the complete picture.

    Used when an agent needs the full upstream context, or when
    warm-loading Redis cache from Postgres at pipeline start.

    Example::

        AgentContextSnapshot(
            project_uid="proj_abc123",
            phases={
                "intent": PhaseContext(...),
                "design": PhaseContext(...),
            },
        )
    """

    project_uid: str = Field(..., description="Project identifier")
    phases: Dict[str, PhaseContext] = Field(
        default_factory=dict,
        description="Map of phase_name → PhaseContext",
    )
    updated_at: float = Field(default_factory=time.time, description="Last update timestamp")

    @property
    def phase_names(self) -> List[str]:
        """Return list of populated phase names."""
        return list(self.phases.keys())

    @property
    def phase_count(self) -> int:
        """Number of phases with context."""
        return len(self.phases)

    def get_phase_data(self, phase: str) -> Dict[str, Any]:
        """
        Get raw data dict for a specific phase.

        Returns:
            Phase data dict, or empty dict if phase not found.
        """
        ctx = self.phases.get(phase)
        return ctx.data if ctx else {}

    def merge_phase_data(self) -> Dict[str, Dict[str, Any]]:
        """
        Flatten to ``{phase_name: data_dict}`` for simple downstream use.

        Returns:
            Dict mapping phase names to their raw data dicts.
        """
        return {name: ctx.data for name, ctx in self.phases.items()}
