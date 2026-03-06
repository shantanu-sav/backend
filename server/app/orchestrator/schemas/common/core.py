"""
Core Agent Schemas
==================

Generic schemas for agent registration and execution results.
These wrap any agent regardless of its specific input/output schema.
"""

from __future__ import annotations

import time
from typing import Any, Dict
from pydantic import BaseModel, Field

from .enums import AgentStateEnum


class AgentRegistration(BaseModel):
    """Metadata stored when registering an agent with the registry."""
    name: str = Field(..., description="Unique agent identifier (snake_case)")
    description: str = Field(default="", description="Human-readable purpose")
    version: str = Field(default="1.0.0")
    timeout_seconds: float = Field(default=60.0, ge=1.0, description="Max execution time before kill")
    enabled: bool = Field(default=True, description="Can be disabled without un-registering")
    config: Dict[str, Any] = Field(default_factory=dict, description="Agent-specific config")


class AgentResult(BaseModel):
    """
    Return value produced by a single agent execution.
    
    This is a generic wrapper - the actual output schema is agent-specific
    and stored in the `output` dict.
    
    Supports retry tracking and checkpoint data for human-in-the-loop.
    """
    agent_name: str
    trace_id: str | None = None  # Trace ID for request tracking
    state: AgentStateEnum
    output: Dict[str, Any] = Field(default_factory=dict, description="Agent-specific output")
    error: str | None = None
    started_at: float = Field(default_factory=time.time)
    finished_at: float | None = None
    duration_ms: float | None = None
    
    # Retry tracking
    retry_count: int = Field(default=0, description="Number of retry attempts (0 = first attempt)")
    is_retry: bool = Field(default=False, description="Whether this is a retry execution")
    
    # Checkpoint data for human-in-the-loop
    checkpoint_data: Dict[str, Any] = Field(
        default_factory=dict,
        description="Intermediate state saved for resume/human review"
    )
    has_checkpoint: bool = Field(default=False, description="Whether checkpoint was saved")

    def finalize(
        self,
        state: AgentStateEnum,
        output: Dict[str, Any] | None = None,
        error: str | None = None,
        checkpoint_data: Dict[str, Any] | None = None,
    ) -> None:
        """
        Mark this result as finished, computing duration.
        
        Args:
            state: Final state of the agent
            output: Agent output data
            error: Error message if failed
            checkpoint_data: Checkpoint data for human-in-the-loop
        """
        self.state = state
        self.finished_at = time.time()
        self.duration_ms = round((self.finished_at - self.started_at) * 1000, 2)
        if output is not None:
            self.output = output
        if error is not None:
            self.error = error
        if checkpoint_data is not None:
            self.checkpoint_data = checkpoint_data
            self.has_checkpoint = True
