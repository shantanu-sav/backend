"""
SSE Event Emitter
=================

Pushes AgentEvent objects to all connected SSE clients for a given session.

Design goals:
    - Events are emitted within 100ms of state changes (acceptance criteria).
    - Per-session fan-out: multiple browser tabs can subscribe to the same session.
    - Back-pressure: if a client's queue fills up, old events are dropped (not blocking).
    - Heartbeat keeps the connection alive every 15 seconds.

Usage::

    emitter = SSEEmitter()

    # Producer side (orchestrator engine)
    await emitter.emit(AgentEvent(
        event_type=EventType.AGENT_STARTED,
        session_id="abc-123",
        agent_name="intent_agent",
    ))

    # Consumer side (SSE endpoint)
    async for chunk in emitter.subscribe("abc-123"):
        yield chunk  # already formatted as SSE text frame
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import AsyncGenerator, Dict, Set
from contextlib import asynccontextmanager

from .models import AgentEvent, EventType
from ..utils.trace import get_trace_id

logger = logging.getLogger(__name__)

# Max events buffered per subscriber before we start dropping
_SUBSCRIBER_QUEUE_MAX = 256

# Heartbeat interval in seconds
_HEARTBEAT_INTERVAL = 15.0


class SSEEmitter:
    """
    In-process, asyncio-native SSE fan-out for orchestrator events.

    Thread-safety: all public methods are coroutine-based and use asyncio
    primitives, so they are safe for a single event-loop (FastAPI's default).
    """

    def __init__(self) -> None:
        # session_id -> set of asyncio.Queue (one per subscriber)
        self._subscribers: Dict[str, Set[asyncio.Queue]] = {}
        self._event_counter: int = 0
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Producer API
    # ------------------------------------------------------------------

    async def emit(self, event: AgentEvent) -> None:
        """
        Broadcast an event to every subscriber of the session.

        Assigns a monotonic event_id and fans out non-blocking.
        Auto-populates trace_id from async context if not already set.
        If a subscriber queue is full, the event is dropped for that subscriber
        (logged as warning) — never blocks the orchestrator.
        """
        # Auto-populate trace_id from context if not set
        if not event.trace_id:
            event.trace_id = get_trace_id()
        
        async with self._lock:
            self._event_counter += 1
            event.event_id = str(self._event_counter)

        queues = self._subscribers.get(event.session_id, set())
        if not queues:
            logger.debug(f"No subscribers for session {event.session_id}, event buffered: {event.event_type.value}")
            return

        sse_frame = event.to_sse()
        dropped = 0
        for q in queues:
            try:
                q.put_nowait(sse_frame)
            except asyncio.QueueFull:
                dropped += 1
        if dropped:
            logger.warning(
                f"Dropped event {event.event_type.value} for {dropped}/{len(queues)} "
                f"slow subscribers on session {event.session_id}"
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
    # Consumer API
    # ------------------------------------------------------------------

    async def subscribe(self, session_id: str) -> AsyncGenerator[str, None]:
        """
        Async generator that yields SSE text frames for a session.

        Includes automatic heartbeat to keep the connection alive.
        Cleans up on generator close (client disconnect).
        """
        queue: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAX)

        async with self._lock:
            if session_id not in self._subscribers:
                self._subscribers[session_id] = set()
            self._subscribers[session_id].add(queue)

        logger.info(f"SSE subscriber connected: session={session_id}")
        try:
            while True:
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=_HEARTBEAT_INTERVAL)
                    yield frame
                except asyncio.TimeoutError:
                    # Send heartbeat to keep connection alive
                    heartbeat = AgentEvent(
                        event_type=EventType.HEARTBEAT,
                        session_id=session_id,
                        data={"ts": time.time()},
                    )
                    async with self._lock:
                        self._event_counter += 1
                        heartbeat.event_id = str(self._event_counter)
                    yield heartbeat.to_sse()
        except asyncio.CancelledError:
            logger.info(f"SSE subscriber cancelled: session={session_id}")
        finally:
            async with self._lock:
                subs = self._subscribers.get(session_id)
                if subs:
                    subs.discard(queue)
                    if not subs:
                        del self._subscribers[session_id]
            logger.info(f"SSE subscriber disconnected: session={session_id}")

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    async def close_session(self, session_id: str) -> None:
        """
        Signal all subscribers of a session to stop.

        Puts a sentinel *None* into every queue, which the subscriber
        generator can use to break out of the loop.
        """
        async with self._lock:
            queues = self._subscribers.pop(session_id, set())

        for q in queues:
            try:
                q.put_nowait(None)  # type: ignore[arg-type]
            except asyncio.QueueFull:
                pass

        if queues:
            logger.info(f"Closed {len(queues)} SSE subscribers for session {session_id}")

    @property
    def active_sessions(self) -> int:
        return len(self._subscribers)

    @property
    def total_subscribers(self) -> int:
        return sum(len(s) for s in self._subscribers.values())


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
sse_emitter = SSEEmitter()
