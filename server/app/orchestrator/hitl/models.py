"""
HITL Data Models
================

Pure data classes for the human-in-the-loop interrupt system.

Every interrupt request, response, and state snapshot is modeled here.
No business logic — just clean, validated structures that flow through
the manager, events, and API layers.
"""

from __future__ import annotations

import time
import uuid
from enum import StrEnum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class InterruptKind(StrEnum):
    """
    The category of human input being requested.

    Each kind determines the UI widget the client renders and
    the shape of the expected response payload.
    """

    APPROVAL = "approval"
    """Yes / No gate (e.g. 'Deploy to production?')."""

    CHOICE = "choice"
    """Pick one or more from a set of options."""

    TEXT_INPUT = "text_input"
    """Free-form text entry (e.g. 'Provide the API key')."""

    REVIEW = "review"
    """Display artefact for review; user confirms or requests changes."""

    CONFIRMATION = "confirmation"
    """Simple proceed / cancel checkpoint."""


class InterruptPriority(StrEnum):
    """How urgently the user should respond."""

    LOW = "low"
    """Informational — auto-resolve after timeout is acceptable."""

    NORMAL = "normal"
    """Standard checkpoint — pipeline is paused until response."""

    HIGH = "high"
    """Critical gate — must not auto-resolve, no default allowed."""

    CRITICAL = "critical"
    """Blocks deployment or irreversible action. Never auto-resolves."""


class InterruptStatus(StrEnum):
    """Lifecycle states of a single interrupt."""

    PENDING = "pending"
    """Waiting for the user to respond."""

    RESOLVED = "resolved"
    """User provided a response."""

    TIMED_OUT = "timed_out"
    """Auto-resolved after timeout elapsed with default value."""

    CANCELLED = "cancelled"
    """Cancelled by user or system (pipeline aborted)."""

    EXPIRED = "expired"
    """Session ended before the interrupt was resolved."""


# ---------------------------------------------------------------------------
# Request  (agent → user)
# ---------------------------------------------------------------------------

class InterruptRequest(BaseModel):
    """
    A request from an agent for human input.

    Created by calling ``context.ask_human.ask(...)`` inside any agent
    node. The manager persists this to Redis and emits an SSE event so
    the client can render the appropriate UI.

    Attributes:
        interrupt_id:   Globally unique ID for this interrupt.
        session_id:     Orchestrator session this belongs to.
        agent_name:     Which agent is asking.
        kind:           Category of input requested.
        priority:       Urgency level.
        title:          Short summary shown as the dialog header.
        description:    Longer explanation / context for the user.
        options:        For CHOICE kind — list of selectable options.
        default_value:  Value used if the interrupt auto-resolves on timeout.
        metadata:       Arbitrary extra data for the client (e.g. artefact URL).
        timeout_seconds: How long to wait before auto-resolving (0 = forever).
        created_at:     Unix timestamp of creation.
    """

    interrupt_id: str = Field(default_factory=lambda: f"int_{uuid.uuid4().hex[:12]}")
    session_id: str
    agent_name: str
    kind: InterruptKind
    priority: InterruptPriority = InterruptPriority.NORMAL
    title: str
    description: str = ""
    options: List[str] = Field(default_factory=list)
    default_value: Optional[Any] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: Optional[float] = 300.0
    created_at: float = Field(default_factory=time.time)


# ---------------------------------------------------------------------------
# Response  (user → agent)
# ---------------------------------------------------------------------------

class InterruptResponse(BaseModel):
    """
    The user's response to an interrupt request.

    Submitted via the ``POST /orchestrator/sessions/{id}/resume`` endpoint
    or injected by the timeout resolver with ``auto_resolved=True``.

    Attributes:
        interrupt_id:  Must match the pending interrupt.
        value:         The user's input (bool for approval, str for text, etc.).
        auto_resolved: True if the timeout resolver supplied the default_value.
        resolved_at:   Unix timestamp of resolution.
    """

    interrupt_id: str
    value: Any
    auto_resolved: bool = False
    resolved_at: float = Field(default_factory=time.time)


# ---------------------------------------------------------------------------
# State snapshot  (full lifecycle record)
# ---------------------------------------------------------------------------

class InterruptState(BaseModel):
    """
    Complete lifecycle record of an interrupt.

    Stored in Redis for the session's duration and appended to the
    pipeline state's ``interrupt_history`` list so downstream agents
    can inspect prior human decisions.

    Attributes:
        request:    The original interrupt request.
        response:   The user's response (None while pending).
        status:     Current lifecycle status.
        updated_at: Last status change timestamp.
    """

    request: InterruptRequest
    response: Optional[InterruptResponse] = None
    status: InterruptStatus = InterruptStatus.PENDING
    updated_at: float = Field(default_factory=time.time)

    def is_terminal(self) -> bool:
        """Return True if the interrupt is in a final state."""
        return self.status in (
            InterruptStatus.RESOLVED,
            InterruptStatus.TIMED_OUT,
            InterruptStatus.CANCELLED,
            InterruptStatus.EXPIRED,
        )

    def resolve(self, response: InterruptResponse) -> None:
        """Transition to resolved state with the given response."""
        self.response = response
        self.status = (
            InterruptStatus.TIMED_OUT if response.auto_resolved
            else InterruptStatus.RESOLVED
        )
        self.updated_at = time.time()

    def cancel(self) -> None:
        """Transition to cancelled state."""
        self.status = InterruptStatus.CANCELLED
        self.updated_at = time.time()
