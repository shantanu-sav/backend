"""TODO 0.4 — Agent Output Schema.

Every agent returns an AgentOutput. This standardized format enables
the orchestrator to handle all agents uniformly: merge into state,
check for errors, emit SSE events, and pass downstream.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AgentStatus(StrEnum):
    """Outcome of an agent execution."""

    SUCCESS = "success"
    PARTIAL = "partial"  # Completed with degraded output (e.g. fallback defaults)
    FAILED = "failed"


class TokenUsage(BaseModel):
    """LLM token consumption for cost tracking."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0, description="Tokens served from prompt cache")
    cache_write_tokens: int = Field(default=0, ge=0, description="Tokens written to prompt cache")

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def estimated_cost_usd(self) -> float:
        """Rough cost estimate using Sonnet 4.5 pricing as baseline.

        Actual cost depends on model used — this is for monitoring/alerting.
        """
        return (self.input_tokens * 3.0 + self.output_tokens * 15.0) / 1_000_000


class AgentError(BaseModel):
    """Structured error from an agent execution."""

    code: str = Field(..., description="Error code: timeout, llm_error, validation_error, sandbox_error, etc.")
    message: str = Field(..., description="Human-readable error message")
    recoverable: bool = Field(default=True, description="Whether the error can be recovered from")
    details: dict[str, Any] = Field(default_factory=dict, description="Additional error context")


class AgentOutput(BaseModel):
    """Standardized output from every agent.

    Node functions in the LangGraph graph return this, which then gets
    merged into the appropriate channel in PipelineState (e.g. architecture_output).
    """

    agent_name: str = Field(..., description="Which agent produced this output")
    status: AgentStatus = Field(..., description="success | partial | failed")
    data: dict[str, Any] = Field(
        default_factory=dict,
        description="Agent-specific structured output (design blueprint, SEO config, etc.)",
    )
    files_created: list[str] = Field(
        default_factory=list,
        description="File paths created in sandbox (code-generating agents)",
    )
    files_modified: list[str] = Field(
        default_factory=list,
        description="File paths modified in sandbox (update mode)",
    )
    duration_ms: int = Field(default=0, ge=0, description="Execution time in milliseconds")
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    errors: list[AgentError] = Field(default_factory=list, description="Errors encountered during execution")

    @property
    def is_success(self) -> bool:
        return self.status == AgentStatus.SUCCESS

    @property
    def is_failed(self) -> bool:
        return self.status == AgentStatus.FAILED

    @classmethod
    def failed(cls, agent_name: str, error: AgentError, duration_ms: int = 0) -> AgentOutput:
        """Factory for creating a failed output."""
        return cls(
            agent_name=agent_name,
            status=AgentStatus.FAILED,
            errors=[error],
            duration_ms=duration_ms,
        )

    @classmethod
    def degraded(cls, agent_name: str, defaults: dict[str, Any], error: AgentError) -> AgentOutput:
        """Factory for creating a partial/degraded output with fallback defaults."""
        return cls(
            agent_name=agent_name,
            status=AgentStatus.PARTIAL,
            data=defaults,
            errors=[error],
        )
