"""
SSE Event type definitions for the orchestrator.

Every state change in the orchestrator pipeline produces an AgentEvent
that the SSEEmitter pushes to connected clients within 100ms.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class EventType(str, Enum):
    """All SSE event types the orchestrator can emit."""

    # Pipeline-level events
    PIPELINE_STARTED = "pipeline_started"
    PIPELINE_COMPLETED = "pipeline_completed"
    PIPELINE_FAILED = "pipeline_failed"
    PIPELINE_CANCELLED = "pipeline_cancelled"

    # Agent-level events  (core acceptance criteria)
    AGENT_STARTED = "agent_started"
    AGENT_PROGRESS = "agent_progress"
    AGENT_COMPLETED = "agent_completed"
    AGENT_FAILED = "agent_failed"

    # Session-level events
    SESSION_CREATED = "session_created"
    SESSION_EXPIRED = "session_expired"

    # Human-in-the-loop (HITL) events
    APPROVAL_REQUEST = "approval_request"
    APPROVAL_RESOLVED = "approval_resolved"
    PIPELINE_PAUSED = "pipeline_paused"
    PIPELINE_RESUMED = "pipeline_resumed"

    # Generic / conversational response (plan mode)
    GENERIC_RESPONSE = "generic_response"

    # Heartbeat (keeps SSE connection alive)
    HEARTBEAT = "heartbeat"


class AgentEvent(BaseModel):
    """
    A single SSE event emitted by the orchestrator.

    Serialized as:
        event: <event_type>
        data: <json payload>
        id: <event_id>
    """

    event_type: EventType
    session_id: str
    trace_id: Optional[str] = None  # Trace ID for request tracking
    agent_name: Optional[str] = None
    data: Dict[str, Any] = Field(default_factory=dict)
    timestamp: float = Field(default_factory=time.time)
    event_id: Optional[str] = None  # Monotonic, set by emitter

    def to_sse(self) -> str:
        """Format as an SSE text frame."""
        import json

        lines = []
        lines.append(f"event: {self.event_type.value}")
        payload = {
            "session_id": self.session_id,
            "trace_id": self.trace_id,
            "agent_name": self.agent_name,
            "timestamp": self.timestamp,
            **self.data,
        }
        lines.append(f"data: {json.dumps(payload)}")
        if self.event_id:
            lines.append(f"id: {self.event_id}")
        lines.append("")  # trailing blank line
        return "\n".join(lines) + "\n"
