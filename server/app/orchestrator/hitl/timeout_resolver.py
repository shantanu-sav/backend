"""
HITL Timeout Resolver
=====================

Background asyncio task that periodically scans the global pending set
for expired interrupts and auto-resolves them with their default values.

After marking the interrupt as resolved in Redis, it also resumes the
LangGraph graph via ``orchestrator.resume()`` so the pipeline actually
continues with the default value.

Designed to run as a long-lived task started once at application boot::

    import asyncio
    from app.orchestrator.hitl.timeout_resolver import start_timeout_resolver

    # In your FastAPI lifespan or startup event:
    task = asyncio.create_task(start_timeout_resolver())

    # On shutdown:
    task.cancel()

Architecture:
    Uses Redis sorted set ``orch:hitl:pending`` where each member is
    an interrupt_id scored by its expiry timestamp.  Every poll cycle
    we query ``ZRANGEBYSCORE -inf <now>`` to find all expired entries,
    then mark them as resolved with their default value and resume the
    LangGraph graph.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Optional

from app.core.redis_client import get_redis

from .constants import REDIS_PENDING_SET_KEY, TIMEOUT_POLL_INTERVAL
from .manager import human_loop_manager
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# Module-level handle so callers can cancel the background task
_resolver_task: Optional[asyncio.Task] = None


async def _resume_graph_for_timeout(session_id: str, default_value) -> None:
    """
    Enqueue a Celery ``resume_pipeline`` task after a HITL timeout auto-resolve.

    Instead of calling ``orchestrator.resume()`` directly in this process,
    we dispatch a Celery task so the resume runs in an isolated worker —
    consistent with the normal user-initiated resume flow.

    Args:
        session_id:    Session whose pipeline should resume.
        default_value: The default value to feed into the LangGraph
                       ``Command(resume=...)`` call.
    """
    try:
        from app.orchestrator.engine.session_manager import OrchestratorSessionManager

        session_data = await OrchestratorSessionManager.get_session(session_id)
        if not session_data:
            logger.warning(
                f"Timeout resolver: session {session_id} not found, "
                f"cannot resume graph"
            )
            return

        agent_names = json.loads(session_data.get("agent_names", "[]"))
        pipeline_name = session_data.get("pipeline_name", "full_pipeline")
        prompt = session_data.get("prompt", "")
        project_uid = session_data.get("project_uid", "")
        user_id = int(session_data.get("user_id", 0))

        # Enqueue via Celery instead of running directly
        from app.workers.orchestrator_worker import resume_pipeline

        task = resume_pipeline.delay(
            session_id=session_id,
            pipeline_name=pipeline_name,
            agent_names=agent_names,
            resume_value=default_value,
            prompt=prompt,
            project_uid=project_uid,
            user_id=user_id,
        )
        logger.info(
            f"Timeout resolver: enqueued resume task {task.id} "
            f"for session={session_id}"
        )
    except Exception as e:
        logger.error(
            f"Timeout resolver: failed to enqueue resume for "
            f"session={session_id}: {e}",
            exc_info=True,
        )


async def _resolve_expired_interrupts() -> int:
    """
    Scan the pending set and auto-resolve any expired interrupts.

    Returns:
        Number of interrupts auto-resolved in this cycle.
    """
    redis = await get_redis()
    now = time.time()

    # Fetch all interrupt IDs whose expiry score <= now
    expired_ids = await redis.zrangebyscore(
        REDIS_PENDING_SET_KEY, "-inf", str(now),
    )
    if not expired_ids:
        return 0

    resolved = 0
    for raw_id in expired_ids:
        interrupt_id = raw_id.decode() if isinstance(raw_id, bytes) else raw_id

        # Atomic claim: use SET NX as a distributed lock so only one
        # uvicorn worker processes each expired interrupt.
        lock_key = f"orch:hitl:lock:{interrupt_id}"
        claimed = await redis.set(lock_key, "1", nx=True, ex=30)
        if not claimed:
            # Another worker already claimed this interrupt
            continue

        try:
            state = await human_loop_manager.get_interrupt(interrupt_id)
            if state is None:
                await redis.zrem(REDIS_PENDING_SET_KEY, interrupt_id)
                continue

            if state.is_terminal():
                await redis.zrem(REDIS_PENDING_SET_KEY, interrupt_id)
                continue

            # Auto-resolve with the default value via the manager's resolve method
            default_value = state.request.default_value
            logger.info(
                f"Timeout resolver: auto-resolving interrupt {interrupt_id} "
                f"(agent={state.request.agent_name}, default={default_value!r})"
            )

            resolved_ok = await human_loop_manager.resolve_interrupt(
                interrupt_id=interrupt_id,
                value=default_value,
            )

            if not resolved_ok:
                # Already resolved by user (manual HITL) — skip resume
                logger.info(
                    f"Timeout resolver: interrupt {interrupt_id} already resolved "
                    f"(likely by user), skipping resume"
                )
                await redis.zrem(REDIS_PENDING_SET_KEY, interrupt_id)
                continue

            # Resume the LangGraph graph with the default value
            session_id = state.request.session_id
            await _resume_graph_for_timeout(session_id, default_value)

            # Only remove from pending AFTER successful handling
            await redis.zrem(REDIS_PENDING_SET_KEY, interrupt_id)
            resolved += 1

        except Exception as e:
            # Release lock and leave pending entry intact for retry
            logger.error(
                f"Timeout resolver: failed to process interrupt {interrupt_id}: {e}",
                exc_info=True,
            )
            await redis.delete(lock_key)

    return resolved


async def _timeout_resolver_loop() -> None:
    """
    Infinite loop that polls for expired interrupts.

    Runs until cancelled.  Errors are caught and logged so the
    resolver never silently dies.
    """
    logger.info(
        f"HITL timeout resolver started (poll interval={TIMEOUT_POLL_INTERVAL}s)"
    )
    while True:
        try:
            resolved = await _resolve_expired_interrupts()
            if resolved > 0:
                logger.info(f"Timeout resolver: auto-resolved {resolved} interrupt(s)")
        except asyncio.CancelledError:
            logger.info("HITL timeout resolver shutting down")
            raise
        except Exception:
            logger.exception("Timeout resolver encountered an error")

        await asyncio.sleep(TIMEOUT_POLL_INTERVAL)


def start_timeout_resolver() -> asyncio.Task:
    """
    Start the timeout resolver as a background asyncio task.

    Call this once during application startup.  The returned task
    can be cancelled on shutdown.

    Returns:
        The asyncio.Task running the resolver loop.
    """
    global _resolver_task
    if _resolver_task is not None and not _resolver_task.done():
        logger.warning("Timeout resolver is already running")
        return _resolver_task

    _resolver_task = asyncio.create_task(
        _timeout_resolver_loop(),
        name="hitl-timeout-resolver",
    )
    return _resolver_task


def stop_timeout_resolver() -> None:
    """
    Cancel the timeout resolver background task.

    Safe to call even if the resolver isn't running.
    """
    global _resolver_task
    if _resolver_task is not None and not _resolver_task.done():
        _resolver_task.cancel()
        logger.info("HITL timeout resolver cancellation requested")
    _resolver_task = None
