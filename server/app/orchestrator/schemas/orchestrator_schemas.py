"""
Pydantic schemas for the orchestrator domain.

These schemas define the data contracts between the orchestrator, agents,
session manager, SSE emitter, and API layer.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AgentStateEnum(str, Enum):
    """Lifecycle states of a single agent execution."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    SKIPPED = "skipped"


class PipelineStateEnum(str, Enum):
    """Overall pipeline lifecycle states."""
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# ---------------------------------------------------------------------------
# Agent-level schemas
# ---------------------------------------------------------------------------

class AgentRegistration(BaseModel):
    """Metadata stored when registering an agent with the registry."""
    name: str = Field(..., description="Unique agent identifier (snake_case)")
    description: str = Field(default="", description="Human-readable purpose")
    version: str = Field(default="1.0.0")
    timeout_seconds: float = Field(default=60.0, ge=1.0, description="Max execution time before kill")
    enabled: bool = Field(default=True, description="Can be disabled without un-registering")
    config: Dict[str, Any] = Field(default_factory=dict, description="Agent-specific config")


class AgentResult(BaseModel):
    """Return value produced by a single agent execution."""
    agent_name: str
    state: AgentStateEnum
    output: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    started_at: float = Field(default_factory=time.time)
    finished_at: Optional[float] = None
    duration_ms: Optional[float] = None

    def finalize(self, state: AgentStateEnum, output: Dict[str, Any] | None = None, error: str | None = None) -> None:
        """Mark this result as finished, computing duration."""
        self.state = state
        self.finished_at = time.time()
        self.duration_ms = round((self.finished_at - self.started_at) * 1000, 2)
        if output is not None:
            self.output = output
        if error is not None:
            self.error = error


# ---------------------------------------------------------------------------
# Pipeline-level schemas
# ---------------------------------------------------------------------------

class PipelineStep(BaseModel):
    """
    A single step in a pipeline.

    A step can run one agent (sequential) or multiple agents in parallel.
    This is the unit of composition — pipelines are lists of steps.

    Examples::

        # Sequential step (one agent)
        PipelineStep(agents=["intent_agent"])

        # Parallel step (multiple agents run concurrently)
        PipelineStep(agents=["screenshot_agent", "seo_agent"], parallel=True)
    """
    agents: List[str] = Field(..., min_length=1, description="Agent name(s) for this step")
    parallel: bool = Field(default=False, description="Run agents in this step concurrently")


class PipelineConfig(BaseModel):
    """
    Defines which agents run and in what order.

    Two ways to configure:

    1. **Simple** — flat list of agent names (all sequential):
       ``PipelineConfig(agent_names=["a", "b", "c"])``

    2. **Advanced** — explicit steps with parallel groups:
       ``PipelineConfig(steps=[
           PipelineStep(agents=["a"]),
           PipelineStep(agents=["b", "c"], parallel=True),
           PipelineStep(agents=["d"]),
       ])``

    If both are provided, ``steps`` takes precedence.
    """
    name: str = Field(default="default", description="Pipeline name")
    agent_names: List[str] = Field(default_factory=list, description="Simple: ordered agent names (all sequential)")
    steps: List[PipelineStep] = Field(default_factory=list, description="Advanced: explicit steps with parallel support")
    stop_on_failure: bool = Field(default=True, description="Abort remaining steps on failure")
    metadata: Dict[str, Any] = Field(default_factory=dict)

    def resolve_steps(self) -> List[PipelineStep]:
        """Return the canonical step list, converting agent_names if needed."""
        if self.steps:
            return self.steps
        # Convert flat agent_names into one-agent-per-step (sequential)
        return [PipelineStep(agents=[name]) for name in self.agent_names]

    def all_agent_names(self) -> List[str]:
        """Flat list of every agent name across all steps."""
        names: List[str] = []
        for step in self.resolve_steps():
            names.extend(step.agents)
        return names


class PipelineResult(BaseModel):
    """Aggregated result of the entire pipeline execution."""
    session_id: str
    pipeline_name: str
    state: PipelineStateEnum
    agent_results: List[AgentResult] = Field(default_factory=list)
    started_at: float = Field(default_factory=time.time)
    finished_at: Optional[float] = None
    duration_ms: Optional[float] = None
    error: Optional[str] = None

    def finalize(self, state: PipelineStateEnum, error: str | None = None) -> None:
        self.state = state
        self.finished_at = time.time()
        self.duration_ms = round((self.finished_at - self.started_at) * 1000, 2)
        if error:
            self.error = error


# ---------------------------------------------------------------------------
# Session / API schemas
# ---------------------------------------------------------------------------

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
    current_agent: Optional[str] = None
    progress_pct: int = 0
    agent_results: List[AgentResult] = Field(default_factory=list)
    error: Optional[str] = None
    started_at: Optional[float] = None
    duration_ms: Optional[float] = None
