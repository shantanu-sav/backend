"""TODO 0.5 — SSE Event Types.

All events streamed to the frontend via Redis Pub/Sub → SSE endpoint.
Each event is a Pydantic model that serializes to JSON for the SSE data field.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EventType(StrEnum):
    """All SSE event types."""

    # Agent lifecycle
    AGENT_STARTED = "agent_started"
    AGENT_PROGRESS = "agent_progress"
    AGENT_COMPLETED = "agent_completed"
    AGENT_FAILED = "agent_failed"

    # Pipeline control
    PIPELINE_PAUSED = "pipeline_paused"
    PIPELINE_RESUMED = "pipeline_resumed"

    # HITL
    INPUT_REQUIRED = "input_required"
    CLARIFICATION_NEEDED = "clarification_needed"
    SCOPE_CONFIRMATION = "scope_confirmation"
    FEEDBACK_LIMIT_REACHED = "feedback_limit_reached"

    # Terminal
    BUILD_COMPLETED = "build_completed"
    UPDATE_COMPLETED = "update_completed"
    BUILD_FAILED = "build_failed"


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


class SSEEvent(BaseModel):
    """Base class for all SSE events."""

    event_type: EventType
    build_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def to_sse(self) -> str:
        """Format as SSE wire format: event: <type>\ndata: <json>\n\n"""
        return f"event: {self.event_type.value}\ndata: {self.model_dump_json()}\n\n"


# ---------------------------------------------------------------------------
# Agent lifecycle events
# ---------------------------------------------------------------------------


class AgentStartedEvent(SSEEvent):
    """Emitted when a node function begins executing an agent."""

    event_type: EventType = EventType.AGENT_STARTED
    agent_name: str
    phase: str = Field(default="", description="Current pipeline phase for UI progress bar")


class AgentProgressEvent(SSEEvent):
    """Emitted mid-execution for long-running agents (ReAct iterations)."""

    event_type: EventType = EventType.AGENT_PROGRESS
    agent_name: str
    message: str = Field(default="", description="Human-readable progress update")
    iteration: int = Field(default=1, description="Current ReAct iteration")
    max_iterations: int = Field(default=2)


class AgentCompletedEvent(SSEEvent):
    """Emitted when an agent finishes successfully."""

    event_type: EventType = EventType.AGENT_COMPLETED
    agent_name: str
    duration_ms: int = 0
    status: str = Field(default="success", description="success | partial")
    summary: str = Field(default="", description="Brief human-readable summary of what was produced")


class AgentFailedEvent(SSEEvent):
    """Emitted when an agent fails."""

    event_type: EventType = EventType.AGENT_FAILED
    agent_name: str
    error_code: str = ""
    error_message: str = ""
    recovery_action: str = Field(default="", description="abort | degrade | repair | skip | request_input")


# ---------------------------------------------------------------------------
# Pipeline control events
# ---------------------------------------------------------------------------


class PipelinePausedEvent(SSEEvent):
    """Emitted when pipeline pauses at a HITL checkpoint."""

    event_type: EventType = EventType.PIPELINE_PAUSED
    checkpoint: str
    approval_request: dict[str, Any] = Field(
        default_factory=dict,
        description="Serialized ApprovalRequest for the frontend",
    )


class PipelineResumedEvent(SSEEvent):
    """Emitted when user responds to a HITL checkpoint and pipeline continues."""

    event_type: EventType = EventType.PIPELINE_RESUMED
    checkpoint: str
    action: str = Field(description="approve | request_changes | restart")
    feedback_round: int = 0


# ---------------------------------------------------------------------------
# HITL / System interrupt events
# ---------------------------------------------------------------------------


class InputRequiredEvent(SSEEvent):
    """System-initiated interrupt: missing API key or required config."""

    event_type: EventType = EventType.INPUT_REQUIRED
    input_type: str = Field(description="api_key | config | credentials")
    message: str = Field(description="What's needed and why")
    required_fields: list[str] = Field(default_factory=list)


class ClarificationNeededEvent(SSEEvent):
    """System-initiated interrupt: ambiguous change request."""

    event_type: EventType = EventType.CLARIFICATION_NEEDED
    question: str = Field(description="What needs clarification")
    options: list[str] = Field(default_factory=list, description="Suggested options if applicable")


class ScopeConfirmationEvent(SSEEvent):
    """System-initiated interrupt: large update affecting many agents."""

    event_type: EventType = EventType.SCOPE_CONFIRMATION
    affected_agents: list[str] = Field(default_factory=list)
    estimated_duration_seconds: int = 0
    change_summary: str = ""


class FeedbackLimitReachedEvent(SSEEvent):
    """Emitted when max feedback rounds exhausted at a checkpoint."""

    event_type: EventType = EventType.FEEDBACK_LIMIT_REACHED
    checkpoint: str
    rounds_used: int
    forced_options: list[str] = Field(
        default_factory=lambda: ["approve", "restart"],
        description="Only approve or restart allowed at this point",
    )


# ---------------------------------------------------------------------------
# Terminal events
# ---------------------------------------------------------------------------


class BuildCompletedEvent(SSEEvent):
    """Full build finished successfully."""

    event_type: EventType = EventType.BUILD_COMPLETED
    live_url: str = ""
    deployment_id: str = ""
    total_duration_ms: int = 0
    total_cost_usd: float = 0.0
    screenshot_url: str = ""


class UpdateCompletedEvent(SSEEvent):
    """Partial update finished successfully."""

    event_type: EventType = EventType.UPDATE_COMPLETED
    live_url: str = ""
    changes_applied: list[str] = Field(default_factory=list)
    agents_executed: list[str] = Field(default_factory=list)
    total_duration_ms: int = 0


class BuildFailedEvent(SSEEvent):
    """Build failed terminally."""

    event_type: EventType = EventType.BUILD_FAILED
    error_code: str = ""
    error_message: str = ""
    failed_agent: str = ""
    partial_results: dict[str, Any] = Field(default_factory=dict)
