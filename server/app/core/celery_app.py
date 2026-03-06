"""
Celery Application — Orchestrator Pipeline Execution
=====================================================

Configures Celery with Redis as both **broker** and **result backend**.

Architecture::

    FastAPI API  ──.delay()──▶  Redis (broker)  ──▶  Celery Worker
                                                         │
                                                    orchestrator.run()
                                                    orchestrator.resume()
                                                         │
                                                    Redis (result backend)

Only the ``orchestrator`` queue is defined here.
ARQ continues to handle ``generation_worker`` and ``context_worker``.

Worker startup::

    celery -A app.core.celery_app worker -Q orchestrator \\
        --autoscale=20,4 --loglevel=info

Concurrency:
    - ``--autoscale=20,4``  → min 4 prefork children, scales up to 20
    - Each child runs one pipeline at a time (long-running, I/O-bound)
    - ``prefetch_multiplier=1`` → each child buffers at most 1 extra task
    - ``acks_late=True`` → tasks re-queue on worker crash (at-least-once)
"""

from __future__ import annotations

import logging

from celery import Celery
from celery.signals import setup_logging as celery_setup_logging
from app.core.config import settings

# ---------------------------------------------------------------------------
# Celery instance
# ---------------------------------------------------------------------------

celery_app = Celery(
    "orchestrator",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.orchestrator_worker"],
)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

celery_app.conf.update(
    # ── Serialization ──────────────────────────────────────────────────
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,

    # ── Queue routing ──────────────────────────────────────────────────
    # Only the "orchestrator" queue is used; ARQ handles the rest.
    task_default_queue="orchestrator",
    task_routes={
        "app.workers.orchestrator_worker.*": {"queue": "orchestrator"},
    },

    # ── Timeouts & limits ──────────────────────────────────────────────
    # Pipelines can run 5–10 min; set generous limits.
    task_soft_time_limit=1800,          # 30 min — raises SoftTimeLimitExceeded
    task_time_limit=2100,               # 35 min — hard SIGKILL
    result_expires=3600,                # Results kept 1 hr in Redis

    # ── Reliability ────────────────────────────────────────────────────
    task_acks_late=True,                # ACK *after* execution, not before
    worker_prefetch_multiplier=1,       # Buffer 1 extra task per child
    task_reject_on_worker_lost=True,    # Re-queue if child is killed

    # ── Worker pool ────────────────────────────────────────────────────
    # Actual concurrency set via CLI --autoscale=20,4 (min 4, max 20).
    # Default fallback if --autoscale is not passed:
    worker_concurrency=4,
)

# ---------------------------------------------------------------------------
# Auto-discover tasks
# ---------------------------------------------------------------------------
# Scans app.workers for @shared_task / @celery_app.task decorated functions.
celery_app.autodiscover_tasks(["app.workers"])


# ---------------------------------------------------------------------------
# Override Celery's default logging
# ---------------------------------------------------------------------------
# Connecting to this signal **prevents** Celery from configuring its own
# logging subsystem.  Our structured formatters (CompactJSONFormatter /
# HumanReadableFormatter) take over — they include trace_id, session_id,
# correlation_id fields that Celery's default format lacks.

@celery_setup_logging.connect
def _configure_celery_logging(**kwargs):                 # noqa: E303
    from app.core.logging_config import setup_logging as app_setup_logging, reset_logging_configuration
    from app.middleware.request_id import LoggingContextFilter

    # Reset singleton in case it was already set (e.g. by FastAPI import path)
    reset_logging_configuration()

    app_setup_logging(
        log_level=settings.log_level,
        log_dir=settings.log_path,
        app_name="vibe_coder",
        compact=True,
        dev_mode=settings.debug,
    )

    # Attach context filter to all root handlers so that every log record
    # gets trace_id / session_id / correlation_id injected.
    root = logging.getLogger()
    ctx_filter = LoggingContextFilter()
    for handler in root.handlers:
        if not any(isinstance(f, LoggingContextFilter) for f in handler.filters):
            handler.addFilter(ctx_filter)
