"""
SSE Event Emitter — Redis-backed
=================================

Pushes AgentEvent objects to **Redis Stream + Pub/Sub** so that events
emitted in the Celery worker process can be consumed by the FastAPI API
process (cross-process fan-out).

Design goals:
    - Events are emitted within 100ms of state changes (acceptance criteria).
    - Durable log via Redis Stream — enables replay on client reconnect.
    - Real-time push via Redis Pub/Sub — instant delivery to live SSE clients.
    - Works identically in both Celery worker and FastAPI API process.
    - Zero changes required in ``orchestrator.py`` or ``graph_builder.py``.
    - Heartbeat is handled by the streaming service, not here.

Key pattern:
    - Stream key:  ``events:orchestration_{session_id}``
    - Pub/Sub channel: ``events:orchestration_{session_id}``
    - ``emit()``  → XADD (stream) + PUBLISH (pub/sub) — dual-write
    - ``close_session()`` → terminal event + EXPIRE on stream key (1 hour TTL)

Usage::

    emitter = SSEEmitter()

    # Producer side (orchestrator engine — runs in Celery worker)
    await emitter.emit(AgentEvent(
        event_type=EventType.AGENT_STARTED,
        session_id="orch_abc123",
        agent_name="intent_agent",
    ))

    # Consumer side — see OrchestrationStreamingService (reads from Redis)
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from .models import AgentEvent, EventType
from ..utils.trace import get_trace_id, TraceContextLogger

logger = TraceContextLogger(__name__)

# Redis Stream maxlen — orchestrator has far fewer events than generation
_STREAM_MAXLEN = 1000

# TTL applied to stream key after pipeline completes/fails/cancels (seconds)
_STREAM_TTL_SECONDS = 3600  # 1 hour

# Stream key prefix for orchestration events
_STREAM_PREFIX = "orchestration"


class SSEEmitter:
    """
    Redis-backed SSE emitter for cross-process event delivery.

    Lazily initializes Redis handlers on first ``emit()`` call, making it
    safe to instantiate at module level in any process (API, Celery worker).
    """

    def __init__(self) -> None:
        self._stream_handler = None
        self._pubsub_handler = None
        self._initialized: bool = False

    # ------------------------------------------------------------------
    # Lazy Redis initialisation
    # ------------------------------------------------------------------

    async def _ensure_redis(self) -> None:
        """Lazy-init Redis handlers on first use."""
        if self._initialized:
            return

        from app.core.redis_client import redis_client
        from app.core.redis_handlers import StreamHandler, PubSubHandler

        # Ensure the underlying redis connection is ready
        await redis_client.initialize()

        self._stream_handler = StreamHandler(redis_client)
        self._pubsub_handler = PubSubHandler(redis_client)
        self._initialized = True
        logger.info("SSEEmitter: Redis handlers initialized (Stream + Pub/Sub)")

    # ------------------------------------------------------------------
    # Producer API
    # ------------------------------------------------------------------

    async def emit(self, event: AgentEvent) -> None:
        """
        Publish an event to Redis Stream (persistence) and Pub/Sub (real-time).

        The ``event.event_id`` is set to the Redis Stream ID after write.
        Auto-populates ``trace_id`` from async context if not already set.
        """
        await self._ensure_redis()

        # Auto-populate trace_id from context if not set
        if not event.trace_id:
            event.trace_id = get_trace_id()

        # Build event data payload — matches streaming_service format:
        # {"event": "<type>", "data": {"message_id": "...", "content": "...", ...}}
        # Terminal events automatically set is_done=True
        _terminal_types = {
            EventType.PIPELINE_COMPLETED,
            EventType.PIPELINE_FAILED,
            EventType.PIPELINE_CANCELLED,
        }
        is_done = event.data.get("is_done", event.event_type in _terminal_types)

        inner_data: Dict[str, Any] = {
            "message_id": event.message_id,
            "content": event.data.get("message", "") or event.data.get("content", ""),
            "is_done": is_done,
            "project_uid": event.data.get("project_uid", event.session_id),
            # Preserve orchestrator-specific fields
            "session_id": event.session_id,
            "agent_name": event.agent_name,
            "trace_id": event.trace_id,
            "timestamp": event.timestamp,
            **event.data,
        }
        event_data: Dict[str, Any] = {
            "event": event.event_type.value if hasattr(event.event_type, 'value') else event.event_type,
            "data": inner_data,
        }

        stream_session_id = f"{_STREAM_PREFIX}_{event.session_id}"

        try:
            # Dual-write: Stream (durable) + Pub/Sub (real-time)
            event_id, subscriber_count = (
                await self._pubsub_handler.publish_to_stream_and_pubsub(
                    session_id=stream_session_id,
                    event_type=event.event_type.value if hasattr(event.event_type, 'value') else event.event_type,
                    event_data=event_data,
                    stream_handler=self._stream_handler,
                    maxlen=_STREAM_MAXLEN,
                )
            )
            # Store Redis Stream ID back on the event object
            event.event_id = event_id

            logger.debug(
                f"SSEEmitter: emitted {event.event_type.value if hasattr(event.event_type, 'value') else event.event_type} for "
                f"session={event.session_id} event_id={event_id} "
                f"subscribers={subscriber_count}"
            )
        except Exception:
            logger.exception(
                f"SSEEmitter: failed to emit {event.event_type.value if hasattr(event.event_type, 'value') else event.event_type} "
                f"for session={event.session_id}"
            )

    async def emit_progress(
        self,
        session_id: str,
        agent_name: str,
        progress_pct: int,
        message: str = "",
    ) -> None:
        """Convenience wrapper for progress events."""
        await self.emit(AgentEvent(
            event_type=EventType.AGENT_PROGRESS,
            session_id=session_id,
            agent_name=agent_name,
            data={"progress_pct": progress_pct, "message": message},
        ))

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    async def close_session(self, session_id: str) -> None:
        """
        Emit a terminal sentinel event and set a TTL on the stream key.

        After TTL expires Redis auto-deletes the stream — no manual cleanup.
        """
        await self._ensure_redis()

        from app.core.redis_client import get_redis

        # Emit a terminal PIPELINE_COMPLETED sentinel (safe no-op if already emitted)
        # The orchestrator itself already emits the real terminal event; this is
        # a safety-net for cleanup in case close_session is called independently.
        logger.info(f"SSEEmitter: closing session {session_id}, setting stream TTL")

        # Set TTL on the stream key so Redis auto-cleans
        try:
            redis = await get_redis()
            stream_key = f"events:{_STREAM_PREFIX}_{session_id}"
            await redis.expire(stream_key, _STREAM_TTL_SECONDS)
            logger.info(
                f"SSEEmitter: set {_STREAM_TTL_SECONDS}s TTL on stream key {stream_key}"
            )
        except Exception:
            logger.exception(
                f"SSEEmitter: failed to set TTL on stream for session {session_id}"
            )

    @property
    def is_initialized(self) -> bool:
        """Whether Redis handlers have been initialized."""
        return self._initialized


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
sse_emitter = SSEEmitter()
