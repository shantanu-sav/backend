"""TODO 0.6 — HITL Configuration Models.

These models control when the pipeline pauses for human review,
how feedback rounds work, and what approval payloads look like.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class TimeoutPolicy(StrEnum):
    """What happens when a HITL checkpoint times out."""

    AUTO_APPROVE_30M = "auto_approve_30m"
    PAUSE_INDEFINITELY = "pause_indefinitely"
    NOTIFY_AND_EXTEND = "notify_and_extend"


class CheckpointID(StrEnum):
    """Valid HITL checkpoint locations in the pipeline."""

    AFTER_INTENT = "after_intent"
    AFTER_DESIGN = "after_design"
    AFTER_FRONTEND = "after_frontend"
    AFTER_TESTING = "after_testing"
    BEFORE_DEPLOY = "before_deploy"


class HITLConfig(BaseModel):
    """Configuration for Human-in-the-Loop checkpoints.

    Set once at build start, consulted by each HITL checkpoint node.
    """

    enabled_checkpoints: list[CheckpointID] = Field(
        default_factory=lambda: [
            CheckpointID.AFTER_DESIGN,
            CheckpointID.AFTER_FRONTEND,
            CheckpointID.BEFORE_DEPLOY,
        ],
        description="Which checkpoints will pause for review",
    )
    timeout_policy: TimeoutPolicy = Field(
        default=TimeoutPolicy.AUTO_APPROVE_30M,
        description="What happens when approval times out",
    )
    max_feedback_rounds: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Max re-run rounds per checkpoint before forcing a decision",
    )


class HITLFeedbackEntry(BaseModel):
    """One round of feedback at a checkpoint."""

    round: int = Field(..., ge=1)
    feedback: str = Field(..., description="User's feedback text")
    output_hash: str = Field(default="", description="Hash of agent output at this round for diffing")
    action: str = Field(..., description="approve | request_changes | restart")


class HITLState(BaseModel):
    """Tracks current progress at a HITL checkpoint.

    Stored in PipelineState.hitl_state and updated on each interrupt/resume cycle.
    """

    checkpoint: CheckpointID | None = Field(
        default=None,
        description="Currently active checkpoint (None if not paused)",
    )
    round: int = Field(default=0, ge=0, description="Current feedback round number")
    history: list[HITLFeedbackEntry] = Field(
        default_factory=list,
        description="All feedback rounds at this checkpoint",
    )

    @property
    def is_paused(self) -> bool:
        return self.checkpoint is not None

    def rounds_remaining(self, max_rounds: int) -> int:
        return max(0, max_rounds - self.round)


class ApprovalOption(BaseModel):
    """A single action the user can take at a checkpoint."""

    action: str = Field(..., description="approve | request_changes | restart")
    label: str = Field(..., description="Display label, e.g. 'Looks good!'")
    description: str = Field(default="", description="Optional explanation")
    requires_feedback: bool = Field(default=False, description="Whether this action needs a text input")


class ApprovalRequest(BaseModel):
    """Payload sent to the frontend when pipeline pauses for review.

    This is the data structure returned by interrupt() to the Celery task,
    which then publishes it as an SSE event.
    """

    checkpoint: CheckpointID
    review_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Agent-specific outputs for review (design preview, screenshots, etc.)",
    )
    options: list[ApprovalOption] = Field(
        default_factory=lambda: [
            ApprovalOption(action="approve", label="Looks good!"),
            ApprovalOption(
                action="request_changes",
                label="Request changes",
                requires_feedback=True,
            ),
            ApprovalOption(action="restart", label="Start over"),
        ],
    )
    timeout_policy: TimeoutPolicy = Field(default=TimeoutPolicy.AUTO_APPROVE_30M)
    feedback_rounds_remaining: int = Field(default=5, ge=0)
