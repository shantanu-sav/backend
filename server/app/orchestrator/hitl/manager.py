"""
Human Loop Manager (Simplified for LangGraph)
===============================================

With LangGraph's ``interrupt()`` / ``Command(resume=...)`` handling the
core pause/resume mechanism, this module is now a **thin query layer**
for the REST API:

- ``get_pending_for_session()`` — query interrupt history from Redis
- ``get_all_for_session()``     — query all interrupts for a session
- ``cancel_all_for_session()``  — cancel pending interrupts

The heavy lifting (durable pause, state persistence, coroutine resume)
is done by LangGraph's dual-layer checkpointer (Redis L1 + PostgreSQL L2).
This module only provides:

1. **Query methods** for the API to inspect interrupt status.
2. **SSE event emission** helpers for real-time client notifications.
3. **Backward-compatible imports** so existing code doesn't break.
4. **Redis tracking** of interrupt history for the REST API.

The old 508-line HumanLoopManager with asyncio.Event + Redis state machine
has been replaced by LangGraph's built-in interrupt mechanism.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from app.core.redis_client import get_redis

from .constants import (
    REDIS_INTERRUPT_KEY,
    REDIS_INTERRUPT_TTL,
    REDIS_PENDING_SET_KEY,
    REDIS_SESSION_INTERRUPTS_KEY,
)
from .models import (
    InterruptKind,
    InterruptPriority,
    InterruptRequest,
    InterruptResponse,
    InterruptState,
    InterruptStatus,
)
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class HumanLoopManager:
    """
    Simplified HITL manager — query + SSE layer only.

    Core pause/resume is handled by LangGraph ``interrupt()`` /
    ``Command(resume=...)``.  This class provides:

    - Query methods for the REST API (get pending, get all)
    - Cancel methods (cancel interrupt, cancel all for session)
    - SSE emission helpers
    - Redis-based interrupt history tracking

    The old ``request_interrupt()`` / ``resolve_interrupt()`` with
    asyncio.Event are no longer needed — LangGraph handles that
    via the dual-layer checkpointer (Redis for speed + PostgreSQL
    for durability).
    """

    def __init__(self) -> None:
        pass  # No in-process events needed — LangGraph handles pause/resume

    # ------------------------------------------------------------------
    # Track interrupts (for API queries & SSE)
    # ------------------------------------------------------------------

    async def track_interrupt(
        self,
        session_id: str,
        agent_name: str,
        interrupt_data: Dict[str, Any],
    ) -> str:
        """
        Record an interrupt in Redis for API query purposes.

        Called by the SSE layer when an interrupt is emitted so the
        GET /interrupts endpoint can list them.

        Returns:
            The interrupt_id.
        """
        interrupt_id = f"lg_{session_id}_{agent_name}_{int(time.time())}"

        request = InterruptRequest(
            session_id=session_id,
            agent_name=agent_name,
            kind=InterruptKind(interrupt_data.get("kind", "confirmation")),
            priority=InterruptPriority(interrupt_data.get("priority", "normal")),
            title=interrupt_data.get("title", ""),
            description=interrupt_data.get("description", ""),
            options=interrupt_data.get("options", []),
            default_value=interrupt_data.get("default_value"),
            timeout_seconds=interrupt_data.get("timeout_seconds") or 300,
            metadata=interrupt_data.get("metadata", {}),
        )
        # Override the auto-generated ID with our predictable one
        request.interrupt_id = interrupt_id

        state = InterruptState(request=request)
        await self._persist_state(state)

        logger.info(
            f"HITL interrupt tracked: id={interrupt_id} "
            f"session={session_id} agent={agent_name}"
        )
        return interrupt_id

    # ------------------------------------------------------------------
    # Resolve / Cancel  (for API endpoints)
    # ------------------------------------------------------------------

    async def resolve_interrupt(
        self,
        interrupt_id: str,
        value: Any,
        *,
        emitter: Any | None = None,
    ) -> bool:
        """
        Mark an interrupt as resolved in Redis.

        Note: The actual graph resumption happens via
        ``graph.ainvoke(Command(resume=value), config)`` in the
        orchestrator's ``resume()`` method.  This only updates the
        Redis tracking state for API queries.

        Returns:
            True if the interrupt was found and marked as resolved.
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
        state.resolve(response)
        await self._persist_state(state)
        await self._remove_from_pending(interrupt_id)

        if emitter:
            await self._emit_resolved_event(emitter, state)

        logger.info(f"HITL interrupt resolved: id={interrupt_id} value={value!r}")
        return True

    async def cancel_interrupt(
        self,
        interrupt_id: str,
        *,
        emitter: Any | None = None,
    ) -> bool:
        """Cancel a pending interrupt."""
        state = await self._load_state(interrupt_id)
        if state is None or state.is_terminal():
            return False

        state.cancel()
        await self._persist_state(state)
        await self._remove_from_pending(interrupt_id)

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
        """Cancel all pending interrupts for a session."""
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
    ) -> List[InterruptState]:
        """Return all pending interrupts for a session, oldest first."""
        ids = await self._get_session_interrupt_ids(session_id)
        results: List[InterruptState] = []
        for iid in ids:
            state = await self._load_state(iid)
            if state and state.status == InterruptStatus.PENDING:
                results.append(state)
        return results

    async def get_all_for_session(
        self, session_id: str,
    ) -> List[InterruptState]:
        """Return all interrupts for a session (any status), oldest first."""
        ids = await self._get_session_interrupt_ids(session_id)
        results: List[InterruptState] = []
        for iid in ids:
            state = await self._load_state(iid)
            if state:
                results.append(state)
        return results

    # ------------------------------------------------------------------
    # Internal helpers — Redis persistence
    # ------------------------------------------------------------------

    async def _load_state(self, interrupt_id: str) -> Optional[InterruptState]:
        """Load interrupt state from Redis."""
        redis = await get_redis()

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
        """Write interrupt state to Redis."""
        redis = await get_redis()
        iid = state.request.interrupt_id
        sid = state.request.session_id

        key = REDIS_INTERRUPT_KEY.format(session_id=sid, interrupt_id=iid)
        await redis.set(key, state.model_dump_json(), ex=REDIS_INTERRUPT_TTL)

        # Reverse lookup: interrupt_id → session_id
        reverse_key = f"{REDIS_INTERRUPT_KEY.split('{')[0]}lookup:{iid}"
        await redis.set(reverse_key, sid, ex=REDIS_INTERRUPT_TTL)

        # Session interrupt sorted set (scored by created_at)
        session_key = REDIS_SESSION_INTERRUPTS_KEY.format(session_id=sid)
        await redis.zadd(session_key, {iid: state.request.created_at})
        await redis.expire(session_key, REDIS_INTERRUPT_TTL)

        # Global pending set (for timeout resolver)
        if state.status == InterruptStatus.PENDING:
            expiry = (
                state.request.created_at + state.request.timeout_seconds
                if state.request.timeout_seconds > 0
                else float("inf")
            )
            await redis.zadd(REDIS_PENDING_SET_KEY, {iid: expiry})
        else:
            # Resolved/cancelled — ensure removal from pending set
            await redis.zrem(REDIS_PENDING_SET_KEY, iid)

    async def _remove_from_pending(self, interrupt_id: str) -> None:
        """Remove an interrupt from the global pending set."""
        redis = await get_redis()
        await redis.zrem(REDIS_PENDING_SET_KEY, interrupt_id)

    async def _get_session_interrupt_ids(self, session_id: str) -> List[str]:
        """Return all interrupt IDs for a session, oldest first."""
        redis = await get_redis()
        session_key = REDIS_SESSION_INTERRUPTS_KEY.format(session_id=session_id)
        members = await redis.zrange(session_key, 0, -1)
        return [
            m.decode() if isinstance(m, bytes) else m
            for m in (members or [])
        ]

    # -- SSE event helpers ------------------------------------------------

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
