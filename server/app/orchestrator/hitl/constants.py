"""
HITL Constants
==============

Default timeouts, Redis key patterns, and configuration values
for the human-in-the-loop interrupt system.

All tuneable knobs live here so they can be adjusted from one place
without touching business logic.
"""

from __future__ import annotations

from .models import InterruptKind, InterruptPriority


# ---------------------------------------------------------------------------
# Timeouts (seconds)
# ---------------------------------------------------------------------------

DEFAULT_TIMEOUTS: dict[InterruptKind, float] = {
    InterruptKind.APPROVAL: 300.0,       # 5 minutes
    InterruptKind.CHOICE: 300.0,         # 5 minutes
    InterruptKind.TEXT_INPUT: 600.0,      # 10 minutes
    InterruptKind.REVIEW: 900.0,         # 15 minutes
    InterruptKind.CONFIRMATION: 120.0,   # 2 minutes
}
"""Per-kind default timeout.  Can be overridden per-request."""

PRIORITY_TIMEOUT_MULTIPLIERS: dict[InterruptPriority, float] = {
    InterruptPriority.LOW: 0.5,
    InterruptPriority.NORMAL: 1.0,
    InterruptPriority.HIGH: 2.0,
    InterruptPriority.CRITICAL: 0.0,  # 0 = never auto-resolve
}
"""Multiplied with the kind timeout. CRITICAL = infinite wait."""

# Maximum time an interrupt can stay pending regardless of priority
MAX_INTERRUPT_TIMEOUT: float = 3600.0  # 1 hour

# How often the timeout resolver checks for expired interrupts
TIMEOUT_POLL_INTERVAL: float = 5.0  # seconds


# ---------------------------------------------------------------------------
# Redis key patterns
# ---------------------------------------------------------------------------

REDIS_INTERRUPT_PREFIX = "orch:hitl"
"""Base prefix for all HITL Redis keys."""

REDIS_INTERRUPT_KEY = f"{REDIS_INTERRUPT_PREFIX}:{{session_id}}:{{interrupt_id}}"
"""Per-interrupt state hash."""

REDIS_SESSION_INTERRUPTS_KEY = f"{REDIS_INTERRUPT_PREFIX}:session:{{session_id}}"
"""Sorted set of interrupt IDs for a session, scored by created_at."""

REDIS_PENDING_SET_KEY = f"{REDIS_INTERRUPT_PREFIX}:pending"
"""Global sorted set of all pending interrupts, scored by expiry timestamp.
Used by the timeout resolver to efficiently find expired interrupts."""

REDIS_INTERRUPT_TTL = 7200  # 2 hours — matches session TTL


# ---------------------------------------------------------------------------
# Effective timeout calculation
# ---------------------------------------------------------------------------

def compute_effective_timeout(
    kind: InterruptKind,
    priority: InterruptPriority,
    explicit_timeout: float | None = None,
) -> float:
    """
    Compute the effective timeout for an interrupt.

    Resolution order:
        1. If ``explicit_timeout`` is provided and > 0, use it directly.
        2. Otherwise, ``DEFAULT_TIMEOUTS[kind] * PRIORITY_TIMEOUT_MULTIPLIERS[priority]``.
        3. CRITICAL priority always returns 0.0 (never auto-resolve).
        4. Result is capped at ``MAX_INTERRUPT_TIMEOUT``.

    Args:
        kind: The interrupt kind.
        priority: The interrupt priority.
        explicit_timeout: Caller-supplied override (0 = never).

    Returns:
        Effective timeout in seconds.  0.0 means "wait forever".
    """
    if priority == InterruptPriority.CRITICAL:
        return 0.0

    if explicit_timeout is not None and explicit_timeout > 0:
        return min(explicit_timeout, MAX_INTERRUPT_TIMEOUT)

    base = DEFAULT_TIMEOUTS.get(kind, 300.0)
    multiplier = PRIORITY_TIMEOUT_MULTIPLIERS.get(priority, 1.0)
    effective = base * multiplier

    if effective <= 0:
        return 0.0

    return min(effective, MAX_INTERRUPT_TIMEOUT)
