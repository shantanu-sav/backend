"""
Orchestrator Celery Tasks
=========================

Celery tasks that execute orchestrator pipelines in a **separate worker
process**, fully decoupled from the FastAPI API server.

Task lifecycle::

    1. FastAPI enqueues via  ``run_pipeline.delay(...)``
    2. Redis broker holds the message in the ``orchestrator`` queue
    3. A prefork child process picks it up
    4. The child runs the coroutine on a **long-lived event loop**
    5. ``orchestrator.run()`` / ``.resume()`` executes inside that loop
    6. On completion the child ACKs, result is stored in Redis backend
    7. The child goes idle and waits for the next task

Event loop strategy:
    Each prefork child keeps **one persistent event loop** for its entire
    lifetime.  This is critical because async singletons (``redis_client``,
    ``checkpointer``, ``session_manager``) bind their connections to the
    loop that created them.  Creating a new loop per task would orphan
    those connections and crash on the second task.

Retry policy:
    - ``max_retries=2`` with ``default_retry_delay=10`` seconds.
    - Only **transient** failures (Redis/DB hiccups) should trigger retries.
    - LLM / agent-level errors are handled inside the orchestrator and do
      NOT cause Celery-level retries.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from celery import shared_task
from celery.signals import worker_process_init, worker_process_shutdown
from app.orchestrator.utils.trace import generate_trace_id, set_trace_context, TraceContextLogger
# Deferred imports avoid heavy module loading at fork time.
from langgraph.errors import GraphInterrupt
from app.orchestrator.schemas.pipeline.models import PipelineConfig
from app.orchestrator.engine.orchestrator import orchestrator
# Import the configured Celery app so shared_task binds to it
# (without this, Celery creates a default app pointing at localhost).
from app.core.celery_app import celery_app  # noqa: F401

logger = TraceContextLogger(__name__)


# ---------------------------------------------------------------------------
# Per-child persistent event loop
# ---------------------------------------------------------------------------
# Each prefork child gets ONE event loop that lives for the entire process.
# Async singletons (redis_client, checkpointer, session_manager) bind their
# connections to this loop.  Reusing it across tasks avoids the
# "RuntimeError: Event loop is closed" crash on the second task.

_child_loop: asyncio.AbstractEventLoop | None = None


@worker_process_init.connect
def _on_child_init(**kwargs):
    """Called once when a prefork child process starts.

    Creates the long-lived event loop that all tasks in this child
    will share, and registers orchestrator agents (normally done in
    FastAPI startup, which doesn't run in Celery workers).

    Also initialises structured logging + attaches the LoggingContextFilter
    so that every log record in the worker process includes trace_id,
    session_id, and correlation_id (the same setup that main.py does for
    the FastAPI process).
    """
    global _child_loop
    _child_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(_child_loop)

    # ── Logging setup ─────────────────────────────────────────────────
    # The main Celery process already configured our structured formatters
    # via the setup_logging signal in celery_app.py.  Forked children
    # inherit those handlers + filter, but file-based handlers may hold
    # stale file descriptors, so we reset and re-initialise logging here
    # to get fresh handles.  The LoggingContextFilter is re-attached so
    # that trace_id / session_id are injected from the child's ContextVars.
    try:
        from app.core.logging_config import (
            setup_logging,
            reset_logging_configuration,
        )
        from app.core.config import settings
        from app.middleware.request_id import LoggingContextFilter

        reset_logging_configuration()          # clear the singleton flag
        setup_logging(
            log_level=settings.log_level,
            log_dir=settings.log_path,
            app_name="vibe_coder",
            compact=True,
            dev_mode=settings.debug,
        )

        root = logging.getLogger()
        ctx_filter = LoggingContextFilter()
        for handler in root.handlers:
            if not any(isinstance(f, LoggingContextFilter) for f in handler.filters):
                handler.addFilter(ctx_filter)

        logger.info(f"[Celery] Child PID {os.getpid()}: logging + context filter initialised")
    except Exception as e:
        logger.warning(f"[Celery] Child PID {os.getpid()}: logging setup failed: {e}")

    # Register agents — the factory is empty in worker processes because
    # setup_agents() is only called in FastAPI's on_event("startup").
    try:
        from app.orchestrator.agents import setup_agents
        setup_agents()
        logger.info(f"[Celery] Child PID {os.getpid()}: agents registered, event loop initialised")
    except Exception as e:
        logger.error(f"[Celery] Child PID {os.getpid()}: agent registration failed: {e}")


@worker_process_shutdown.connect
def _on_child_shutdown(**kwargs):
    """Called when a prefork child is about to exit.

    Closes the event loop to release file descriptors and connections
    cleanly.
    """
    global _child_loop
    if _child_loop and not _child_loop.is_closed():
        _child_loop.run_until_complete(_child_loop.shutdown_asyncgens())
        _child_loop.close()
        logger.info(f"[Celery] Child PID {os.getpid()}: event loop closed")
    _child_loop = None


def _get_loop() -> asyncio.AbstractEventLoop:
    """Return the child's persistent event loop.

    Falls back to creating one if called outside prefork context
    (e.g. in tests or ``solo`` pool mode).
    """
    global _child_loop
    if _child_loop is None or _child_loop.is_closed():
        _child_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_child_loop)
    return _child_loop


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

@shared_task(
    bind=True,
    name="app.workers.orchestrator_worker.run_pipeline",
    max_retries=2,
    default_retry_delay=10,
    acks_late=True,
)
def run_pipeline(
    self,
    session_id: str,
    pipeline_name: str,
    agent_names: list[str],
    prompt: str,
    project_uid: str,
    user_id: int,
    stop_on_failure: bool = True,
    metadata: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Execute an orchestrator pipeline end-to-end.

    This is the Celery entry-point that replaces the old
    ``BackgroundTasks.add_task(_run_pipeline)`` pattern.

    Args:
        session_id:      Redis session key (``orch_xxx``).
        pipeline_name:   Human-readable pipeline label.
        agent_names:     Ordered list of agent names to execute.
        prompt:          User's original prompt.
        project_uid:     Project identifier.
        user_id:         User who triggered the run.
        stop_on_failure: Halt pipeline on first agent failure.
        metadata:        Optional extra metadata dict.

    Returns:
        Dict with ``session_id``, ``state``, ``duration_ms``, ``error``.

    Raises:
        self.retry: On transient infrastructure failures (Redis/DB).
    """
    logger.info(
        f"[Celery] run_pipeline: session={session_id} "
        f"pipeline={pipeline_name} agents={agent_names}"
    )

    # Propagate trace_id into the worker's ContextVar so all downstream
    # logging / context writes use the same trace.

    if not trace_id:
        trace_id = generate_trace_id(prefix="trc")
    set_trace_context(trace_id=trace_id, session_id=session_id)

    loop = _get_loop()
    try:
        pipeline = PipelineConfig(
            name=pipeline_name,
            agent_names=agent_names,
            stop_on_failure=stop_on_failure,
            metadata=metadata or {},
        )

        result = loop.run_until_complete(
            orchestrator.run(
                session_id=session_id,
                pipeline=pipeline,
                prompt=prompt,
                project_uid=project_uid,
                user_id=user_id,
                metadata=metadata,
                trace_id=trace_id,
            )
        )

        logger.info(
            f"[Celery] run_pipeline done: session={session_id} "
            f"state={result.state.value} duration={result.duration_ms}ms"
        )
        return {
            "session_id": session_id,
            "state": result.state.value,
            "duration_ms": result.duration_ms,
            "error": result.error,
        }

    except GraphInterrupt:
        # HITL pause — orchestrator should have caught this, but guard here
        # so Celery never retries on a pause.
        logger.info(f"[Celery] run_pipeline paused (HITL): session={session_id}")
        return {
            "session_id": session_id,
            "state": "paused",
            "duration_ms": 0,
            "error": None,
        }

    except Exception as exc:
        logger.error(
            f"[Celery] run_pipeline failed: session={session_id} error={exc}",
            exc_info=True,
        )
        # Retry on transient failures; permanent errors were already
        # handled inside orchestrator.run() and won't reach here.
        raise self.retry(exc=exc)


@shared_task(
    bind=True,
    name="app.workers.orchestrator_worker.resume_pipeline",
    max_retries=2,
    default_retry_delay=10,
    acks_late=True,
)
def resume_pipeline(
    self,
    session_id: str,
    pipeline_name: str,
    agent_names: list[str],
    resume_value: Any,
    prompt: str = "",
    project_uid: str = "",
    user_id: int = 0,
    metadata: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Resume a HITL-paused pipeline from its LangGraph checkpoint.

    Wraps ``orchestrator.resume()`` which uses LangGraph's
    ``Command(resume=value)`` to continue execution from the exact
    node where ``interrupt()`` paused the graph.

    The Celery worker that *ran* the original pipeline and the worker
    that runs this resume task can be **different processes** — state
    continuity is guaranteed by the LangGraph checkpointer (Redis L1 +
    PostgreSQL L2).

    Args:
        session_id:    Redis session key.
        pipeline_name: Pipeline label (needed to rebuild the graph).
        agent_names:   Ordered agent list (needed to rebuild the graph).
        resume_value:  User's response to the HITL interrupt.
        prompt:        Original prompt.
        project_uid:   Project identifier.
        user_id:       User identifier.
        metadata:      Optional metadata.

    Returns:
        Dict with ``session_id``, ``state``, ``duration_ms``, ``error``.
    """
    logger.info(f"[Celery] resume_pipeline: session={session_id}")

    # Propagate trace_id into the worker's ContextVar
    if not trace_id:
        trace_id = generate_trace_id(prefix="trc_resume")
    set_trace_context(trace_id=trace_id, session_id=session_id)

    loop = _get_loop()
    try:
        pipeline = PipelineConfig(
            name=pipeline_name,
            agent_names=agent_names,
        )

        result = loop.run_until_complete(
            orchestrator.resume(
                session_id=session_id,
                pipeline=pipeline,
                resume_value=resume_value,
                prompt=prompt,
                project_uid=project_uid,
                user_id=user_id,
                metadata=metadata,
                trace_id=trace_id,
            )
        )

        logger.info(
            f"[Celery] resume_pipeline done: session={session_id} "
            f"state={result.state.value} duration={result.duration_ms}ms"
        )
        return {
            "session_id": session_id,
            "state": result.state.value,
            "duration_ms": result.duration_ms,
            "error": result.error,
        }

    except GraphInterrupt:
        # Re-paused during resume — not an error.
        logger.info(f"[Celery] resume_pipeline paused (HITL): session={session_id}")
        return {
            "session_id": session_id,
            "state": "paused",
            "duration_ms": 0,
            "error": None,
        }

    except Exception as exc:
        logger.error(
            f"[Celery] resume_pipeline failed: session={session_id} error={exc}",
            exc_info=True,
        )
        raise self.retry(exc=exc)
