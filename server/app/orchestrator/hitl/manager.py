"""
Human Loop Manager
==================

The core engine of the HITL interrupt system.

Responsibilities:
    - Create interrupt requests and persist them to Redis.
    - Park the calling coroutine on an ``asyncio.Event`` until the user responds.
    - Resolve / cancel / expire interrupts and wake the parked coroutine.
    - Emit SSE events so the client renders the appropriate UI.
    - Maintain a global pending set for the timeout resolver.

Architecture:
    Agent calls ``await manager.request_interrupt(...)`` →
        1. InterruptState is persisted to Redis.
        2. SSE event ``APPROVAL_REQUEST`` is emitted.
        3. Coroutine awaits an ``asyncio.Event``.
        4. User submits response via API → ``resolve_interrupt()`` is called.
        5. The Event is set, coroutine resumes with the response.

    If the timeout elapses first, the timeout resolver calls
    ``auto_resolve_interrupt()`` which uses the default_value.

Thread-safety:
    All methods are async and use ``asyncio.Lock`` for in-process
    synchronisation.  Redis provides cross-process consistency.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Dict, Optional

from app.core.redis_client import get_redis

from .constants import (
    REDIS_INTERRUPT_KEY,
    REDIS_INTERRUPT_TTL,
    REDIS_PENDING_SET_KEY,
    REDIS_SESSION_INTERRUPTS_KEY,
    compute_effective_timeout,
)
from .models import (
    InterruptKind,
    InterruptPriority,
    InterruptRequest,
    InterruptResponse,
    InterruptState,
    InterruptStatus,
)

logger = logging.getLogger(__name__)


class HumanLoopManager:
    """
    Singleton manager for all human-in-the-loop interrupts.

    Usage::

        manager = HumanLoopManager()
        response = await manager.request_interrupt(
            session_id="orch_abc123",
            agent_name="deploy_agent",
            kind=InterruptKind.APPROVAL,
            title="Deploy to production?",
            description="About to deploy v2.3.1 to production.",
            default_value=False,
        )
        if response.value:
            # user approved
            ...
    """

    def __init__(self) -> None:
        # interrupt_id → asyncio.Event  (in-process wait handles)
        self._events: Dict[str, asyncio.Event] = {}
        # interrupt_id → InterruptResponse  (set before waking the event)
        self._responses: Dict[str, InterruptResponse] = {}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Request  (agent → user)
    # ------------------------------------------------------------------

    async def request_interrupt(
        self,
        session_id: str,
        agent_name: str,
        kind: InterruptKind,
        title: str,
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.NORMAL,
        options: list[str] | None = None,
        default_value: Any = None,
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
        emitter: Any | None = None,
    ) -> InterruptResponse:
        """
        Create an interrupt and suspend until the user responds.

        This is the primary method agents call (indirectly via
        ``context.ask_human``).  It:

        1. Builds an ``InterruptRequest``.
        2. Persists the ``InterruptState`` to Redis.
        3. Emits an ``APPROVAL_REQUEST`` SSE event.
        4. Awaits an ``asyncio.Event`` until resolution or timeout.

        Args:
            session_id:       Current orchestrator session.
            agent_name:       Calling agent's name.
            kind:             What kind of input is requested.
            title:            Short summary for the dialog header.
            description:      Detailed explanation text.
            priority:         Urgency level.
            options:          Selectable options (for CHOICE kind).
            default_value:    Fallback if auto-resolved on timeout.
            timeout_seconds:  Override the computed effective timeout.
            metadata:         Extra data forwarded to the client.
            emitter:          Optional SSEEmitter — if provided, emits events.

        Returns:
            ``InterruptResponse`` with the user's answer.

        Raises:
            asyncio.CancelledError: If the pipeline is cancelled while waiting.
        """
        effective_timeout = compute_effective_timeout(
            kind, priority, timeout_seconds,
        )

        request = InterruptRequest(
            session_id=session_id,
            agent_name=agent_name,
            kind=kind,
            priority=priority,
            title=title,
            description=description,
            options=options or [],
            default_value=default_value,
            timeout_seconds=effective_timeout,
            metadata=metadata or {},
        )

        state = InterruptState(request=request)

        # Persist to Redis
        await self._persist_state(state)

        # Register in-process wait handle
        event = asyncio.Event()
        async with self._lock:
            self._events[request.interrupt_id] = event

        # Emit SSE event so client renders the dialog
        if emitter:
            await self._emit_request_event(emitter, request)

        logger.info(
            f"HITL interrupt created: id={request.interrupt_id} "
            f"session={session_id} agent={agent_name} kind={kind.value} "
            f"timeout={effective_timeout}s"
        )

        # Wait for user response (or timeout)
        try:
            if effective_timeout > 0:
                await asyncio.wait_for(event.wait(), timeout=effective_timeout)
            else:
                # timeout=0 means wait forever (CRITICAL priority)
                await event.wait()
        except asyncio.TimeoutError:
            # Auto-resolve with default value
            logger.info(
                f"HITL interrupt timed out: id={request.interrupt_id} "
                f"using default_value={default_value!r}"
            )
            auto_response = InterruptResponse(
                interrupt_id=request.interrupt_id,
                value=default_value,
                auto_resolved=True,
            )
            await self._finalize_interrupt(request.interrupt_id, auto_response)
        finally:
            # Always clean up the in-process event
            async with self._lock:
                self._events.pop(request.interrupt_id, None)

        # Return the response (set by resolve, cancel, or timeout)
        response = self._responses.pop(request.interrupt_id, None)
        if response is None:
            # Shouldn't happen, but be defensive
            response = InterruptResponse(
                interrupt_id=request.interrupt_id,
                value=default_value,
                auto_resolved=True,
            )

        return response

    # ------------------------------------------------------------------
    # Resolve  (user → agent)
    # ------------------------------------------------------------------

    async def resolve_interrupt(
        self,
        interrupt_id: str,
        value: Any,
        *,
        emitter: Any | None = None,
    ) -> bool:
        """
        Submit the user's response to a pending interrupt.

        Called by the API route ``POST /sessions/{id}/resume``.

        Args:
            interrupt_id: The interrupt to resolve.
            value:        The user's answer.
            emitter:      Optional SSEEmitter for the resolved event.

        Returns:
            True if the interrupt was pending and successfully resolved.
            False if the interrupt was already in a terminal state.
        """
        state = await self._load_state(interrupt_id)
        if state is None:
            logger.warning(f"resolve_interrupt: interrupt {interrupt_id} not found")
            return False

        if state.is_terminal():
            logger.warning(
                f"resolve_interrupt: interrupt {interrupt_id} is already "
                f"{state.status.value}"
            )
            return False

        response = InterruptResponse(
            interrupt_id=interrupt_id,
            value=value,
        )

        await self._finalize_interrupt(interrupt_id, response, emitter=emitter)

        logger.info(f"HITL interrupt resolved: id={interrupt_id} value={value!r}")
        return True

    # ------------------------------------------------------------------
    # Cancel  (user or system)
    # ------------------------------------------------------------------

    async def cancel_interrupt(
        self,
        interrupt_id: str,
        *,
        emitter: Any | None = None,
    ) -> bool:
        """
        Cancel a pending interrupt (e.g. pipeline aborted).

        Args:
            interrupt_id: The interrupt to cancel.
            emitter:      Optional SSEEmitter for the cancelled event.

        Returns:
            True if the interrupt was pending and cancelled.
        """
        state = await self._load_state(interrupt_id)
        if state is None or state.is_terminal():
            return False

        state.cancel()
        await self._persist_state(state)
        await self._remove_from_pending(interrupt_id)

        # Wake the waiting coroutine with a cancel response
        cancel_response = InterruptResponse(
            interrupt_id=interrupt_id,
            value=None,
            auto_resolved=True,
        )
        async with self._lock:
            self._responses[interrupt_id] = cancel_response
            event = self._events.get(interrupt_id)
            if event:
                event.set()

        if emitter:
            await self._emit_resolved_event(emitter, state)

        logger.info(f"HITL interrupt cancelled: id={interrupt_id}")
        return True

    async def cancel_all_for_session(
        self,
        session_id: str,
        *,
        emitter: Any | None = None,
    ) -> int:
        """
        Cancel all pending interrupts for a session.

        Called when a pipeline is aborted or the session expires.

        Returns:
            Number of interrupts cancelled.
        """
        interrupt_ids = await self._get_session_interrupt_ids(session_id)
        cancelled = 0
        for iid in interrupt_ids:
            if await self.cancel_interrupt(iid, emitter=emitter):
                cancelled += 1
        return cancelled

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    async def get_interrupt(self, interrupt_id: str) -> Optional[InterruptState]:
        """Load a single interrupt state from Redis."""
        return await self._load_state(interrupt_id)

    async def get_pending_for_session(
        self, session_id: str,
    ) -> list[InterruptState]:
        """Return all pending interrupts for a session, oldest first."""
        ids = await self._get_session_interrupt_ids(session_id)
        results: list[InterruptState] = []
        for iid in ids:
            state = await self._load_state(iid)
            if state and state.status == InterruptStatus.PENDING:
                results.append(state)
        return results

    async def get_all_for_session(
        self, session_id: str,
    ) -> list[InterruptState]:
        """Return all interrupts for a session (any status), oldest first."""
        ids = await self._get_session_interrupt_ids(session_id)
        results: list[InterruptState] = []
        for iid in ids:
            state = await self._load_state(iid)
            if state:
                results.append(state)
        return results

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _finalize_interrupt(
        self,
        interrupt_id: str,
        response: InterruptResponse,
        *,
        emitter: Any | None = None,
    ) -> None:
        """
        Apply a response to an interrupt and wake the waiting coroutine.

        Shared by ``resolve_interrupt``, ``cancel_interrupt``, and
        the timeout path inside ``request_interrupt``.
        """
        state = await self._load_state(interrupt_id)
        if state is None:
            return

        state.resolve(response)
        await self._persist_state(state)
        await self._remove_from_pending(interrupt_id)

        # Store response so the waiting coroutine can read it after waking
        async with self._lock:
            self._responses[interrupt_id] = response
            event = self._events.get(interrupt_id)
            if event:
                event.set()

        if emitter:
            await self._emit_resolved_event(emitter, state)

    # -- Redis persistence ------------------------------------------------

    async def _load_state(self, interrupt_id: str) -> Optional[InterruptState]:
        """Load interrupt state from Redis by scanning session keys."""
        redis = await get_redis()

        # We need to find the session_id for this interrupt.
        # Check the global pending set first, then scan.
        # Alternative: store interrupt_id → session_id mapping.
        # For efficiency, we store session_id in interrupt metadata.

        # Strategy: try the pending set to get all interrupt IDs, then
        # iterate session keys. But that's expensive. Instead, store
        # a reverse lookup key.
        reverse_key = f"{REDIS_INTERRUPT_KEY.split('{')[0]}lookup:{interrupt_id}"
        session_id = await redis.get(reverse_key)
        if session_id:
            if isinstance(session_id, bytes):
                session_id = session_id.decode()
            key = REDIS_INTERRUPT_KEY.format(
                session_id=session_id, interrupt_id=interrupt_id,
            )
            raw = await redis.get(key)
            if raw:
                if isinstance(raw, bytes):
                    raw = raw.decode()
                return InterruptState.model_validate_json(raw)

        return None

    async def _persist_state(self, state: InterruptState) -> None:
        """Write interrupt state to Redis hash + add to session set + reverse lookup."""
        redis = await get_redis()
        iid = state.request.interrupt_id
        sid = state.request.session_id

        key = REDIS_INTERRUPT_KEY.format(
            session_id=sid, interrupt_id=iid,
        )
        await redis.set(key, state.model_dump_json(), ex=REDIS_INTERRUPT_TTL)

        # Reverse lookup: interrupt_id → session_id
        reverse_key = f"{REDIS_INTERRUPT_KEY.split('{')[0]}lookup:{iid}"
        await redis.set(reverse_key, sid, ex=REDIS_INTERRUPT_TTL)

        # Add to session's interrupt sorted set (scored by created_at)
        session_key = REDIS_SESSION_INTERRUPTS_KEY.format(session_id=sid)
        await redis.zadd(session_key, {iid: state.request.created_at})
        await redis.expire(session_key, REDIS_INTERRUPT_TTL)

        # If pending, add to global pending set (scored by expiry time)
        if state.status == InterruptStatus.PENDING:
            expiry = (
                state.request.created_at + state.request.timeout_seconds
                if state.request.timeout_seconds > 0
                else float("inf")
            )
            await redis.zadd(REDIS_PENDING_SET_KEY, {iid: expiry})

    async def _remove_from_pending(self, interrupt_id: str) -> None:
        """Remove an interrupt from the global pending set."""
        redis = await get_redis()
        await redis.zrem(REDIS_PENDING_SET_KEY, interrupt_id)

    async def _get_session_interrupt_ids(self, session_id: str) -> list[str]:
        """Return all interrupt IDs for a session, oldest first."""
        redis = await get_redis()
        session_key = REDIS_SESSION_INTERRUPTS_KEY.format(session_id=session_id)
        members = await redis.zrange(session_key, 0, -1)
        return [
            m.decode() if isinstance(m, bytes) else m
            for m in (members or [])
        ]

    # -- SSE event helpers ------------------------------------------------

    async def _emit_request_event(self, emitter: Any, request: InterruptRequest) -> None:
        """Emit an APPROVAL_REQUEST SSE event."""
        from ..events.models import AgentEvent, EventType

        await emitter.emit(AgentEvent(
            event_type=EventType.APPROVAL_REQUEST,
            session_id=request.session_id,
            agent_name=request.agent_name,
            data={
                "interrupt_id": request.interrupt_id,
                "kind": request.kind.value,
                "priority": request.priority.value,
                "title": request.title,
                "description": request.description,
                "options": request.options,
                "default_value": request.default_value,
                "timeout_seconds": request.timeout_seconds,
                "metadata": request.metadata,
            },
        ))

    async def _emit_resolved_event(self, emitter: Any, state: InterruptState) -> None:
        """Emit an APPROVAL_RESOLVED SSE event."""
        from ..events.models import AgentEvent, EventType

        await emitter.emit(AgentEvent(
            event_type=EventType.APPROVAL_RESOLVED,
            session_id=state.request.session_id,
            agent_name=state.request.agent_name,
            data={
                "interrupt_id": state.request.interrupt_id,
                "status": state.status.value,
                "value": state.response.value if state.response else None,
                "auto_resolved": state.response.auto_resolved if state.response else False,
            },
        ))


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

human_loop_manager = HumanLoopManager()
