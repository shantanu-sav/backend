"""
Human-in-the-Loop (HITL) Module
================================

Interrupt system for the orchestrator pipeline, powered by
**LangGraph's built-in ``interrupt()`` / ``Command(resume=...)``**.

Add a human checkpoint **anywhere** in your agent with one call::

    # Yes / No gate
    approved = await context.ask_human.confirm("Deploy to production?")

    # Pick from options
    choice = await context.ask_human.choose("Framework?", ["React", "Vue", "Svelte"])

    # Free-form text
    key = await context.ask_human.ask_text("Enter your API key")

    # Full control
    response = await context.ask_human.ask(
        kind=InterruptKind.REVIEW,
        title="Review generated code",
        metadata={"code": html},
    )

Architecture:
    models.py          — Pure data classes (InterruptRequest, InterruptResponse, etc.)
    constants.py       — Timeouts, Redis keys, config knobs
    manager.py         — Simplified query + SSE layer (LangGraph handles core pause/resume)
    context_mixin.py   — HumanLoopHelper uses LangGraph interrupt() (agent-facing API)
    timeout_resolver.py— Background task for auto-resolving expired interrupts

Core mechanism:
    LangGraph ``interrupt()`` pauses the graph and persists state via
    ``AsyncPostgresSaver``.  ``Command(resume=value)`` resumes from
    the exact checkpoint.  No asyncio.Event or in-process state needed.

Public API:
    - ``HumanLoopHelper``   — bound to ``context.ask_human`` in AgentContext
    - ``human_loop_manager`` — singleton for direct manager access (routes, etc.)
    - ``start_timeout_resolver`` / ``stop_timeout_resolver`` — lifecycle hooks
    - All model classes and enums for type-safe usage
"""

from .models import (
    InterruptKind,
    InterruptPriority,
    InterruptRequest,
    InterruptResponse,
    InterruptState,
    InterruptStatus,
)
from .constants import (
    DEFAULT_TIMEOUTS,
    MAX_INTERRUPT_TIMEOUT,
    PRIORITY_TIMEOUT_MULTIPLIERS,
    TIMEOUT_POLL_INTERVAL,
    compute_effective_timeout,
)
from .manager import HumanLoopManager, human_loop_manager
from .context_mixin import HumanLoopHelper
from .timeout_resolver import start_timeout_resolver, stop_timeout_resolver

__all__ = [
    # Enums
    "InterruptKind",
    "InterruptPriority",
    "InterruptStatus",
    # Models
    "InterruptRequest",
    "InterruptResponse",
    "InterruptState",
    # Manager
    "HumanLoopManager",
    "human_loop_manager",
    # Agent-facing helper
    "HumanLoopHelper",
    # Timeout resolver lifecycle
    "start_timeout_resolver",
    "stop_timeout_resolver",
    # Constants
    "DEFAULT_TIMEOUTS",
    "MAX_INTERRUPT_TIMEOUT",
    "PRIORITY_TIMEOUT_MULTIPLIERS",
    "TIMEOUT_POLL_INTERVAL",
    "compute_effective_timeout",
]
