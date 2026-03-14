"""
SSE Event type definitions for the orchestrator.

Every state change in the orchestrator pipeline produces an AgentEvent
that the SSEEmitter pushes to connected clients within 100ms.
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Dict, Optional, Union
from pydantic import BaseModel, Field


def _generate_message_id() -> str:
    """Generate a unique message ID matching the streaming service format."""
    return f"aimsg_{str(uuid.uuid4()).replace('-', '')[:20]}"


class EventType(str, Enum):
    """All SSE event types the orchestrator can emit."""

    # Intent classification events
    INTENT_STARTED = "intent_started"
    INTENT_COMPLETED = "intent_completed"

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

    event_type: Union[EventType, str]
    session_id: str
    trace_id: Optional[str] = None  # Trace ID for request tracking
    agent_name: Optional[str] = None
    data: Dict[str, Any] = Field(default_factory=dict)
    timestamp: float = Field(default_factory=time.time)
    event_id: Optional[str] = None  # Monotonic, set by emitter
    message_id: str = Field(default_factory=_generate_message_id)

    def to_sse(self) -> str:
        """
        Format as an SSE text frame.

        Matches the streaming_service wire format so the UI can parse it:
            data: {"event": "<type>", "data": {"message_id": "...", ...}}
        """
        import json

        # Terminal events automatically set is_done=True
        _terminal_types = {
            EventType.PIPELINE_COMPLETED,
            EventType.PIPELINE_FAILED,
            EventType.PIPELINE_CANCELLED,
        }
        is_done = self.data.get("is_done", self.event_type in _terminal_types)

        inner_data = {
            "message_id": self.message_id,
            "content": self.data.get("message", "") or self.data.get("content", ""),
            "is_done": is_done,
            "project_uid": self.data.get("project_uid", self.session_id),
            # Preserve all original data fields
            "session_id": self.session_id,
            "trace_id": self.trace_id,
            "agent_name": self.agent_name,
            "timestamp": self.timestamp,
            **self.data,
        }

        payload = {
            "event": self.event_type.value if hasattr(self.event_type, 'value') else self.event_type,
            "data": inner_data,
        }

        lines = []
        if self.event_id:
            lines.append(f"id: {self.event_id}")
        lines.append(f"data: {json.dumps(payload)}")
        lines.append("")  # trailing blank line
        return "\n".join(lines) + "\n"
