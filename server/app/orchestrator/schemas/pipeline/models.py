"""
Pipeline Schemas
================

Schemas for pipeline configuration and execution results.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from ..common.enums import PipelineStateEnum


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
    name: Optional[str] = Field(default=None, description="Pipeline name (set by intent classifier)")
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
    trace_id: str | None = None  # Trace ID for request tracking and debugging
    pipeline_name: Optional[str] = None
    state: PipelineStateEnum = PipelineStateEnum.INIT
    agent_results: List[Any] = Field(default_factory=list)  # List[AgentResult] - import would be circular
    started_at: float = Field(default_factory=time.time)
    finished_at: float | None = None
    duration_ms: float | None = None
    error: str | None = None

    def finalize(self, state: PipelineStateEnum, error: str | None = None) -> None:
        self.state = state
        self.finished_at = time.time()
        self.duration_ms = round((self.finished_at - self.started_at) * 1000, 2)
        if error:
            self.error = error
