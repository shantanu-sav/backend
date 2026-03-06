"""
Per-Agent Timeout Enforcement
=============================

Wraps agent execution in an ``asyncio.wait_for`` with the agent's configured
timeout.  When the timeout fires:

    1. The running coroutine is cancelled (asyncio.CancelledError).
    2. The orchestrator transitions the agent to TIMED_OUT.
    3. An ``agent_failed`` SSE event is emitted with reason: "timeout".

This prevents zombie coroutines from accumulating server memory (sad-path).

Design notes:
    - We rely on asyncio cooperative cancellation.  If an agent uses blocking
      I/O (thread pool executor), we also set a threading.Event so the agent
      can check ``self.cancel_event.is_set()`` in tight loops.
    - For subprocess-based agents (future), the timeout handler should also
      send SIGTERM/SIGKILL to child PIDs.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class TimeoutEnforcer:
    """
    Execute an async callable with a hard timeout.

    Usage::

        enforcer = TimeoutEnforcer()
        result = await enforcer.run(
            coro=agent.execute(context),
            timeout_seconds=agent.timeout_seconds,
            label="intent_agent",
        )
        if enforcer.timed_out:
            ...
    """

    def __init__(self) -> None:
        self.timed_out: bool = False
        self.cancel_event: asyncio.Event = asyncio.Event()

    async def run(
        self,
        coro,
        timeout_seconds: float,
        label: str = "agent",
    ) -> Optional[Dict[str, Any]]:
        """
        Run *coro* with a timeout.

        Returns:
            The coroutine's return value, or None if it timed out.

        On timeout, ``self.timed_out`` is set to True and the coroutine
        is cancelled.
        """
        self.timed_out = False
        self.cancel_event.clear()

        try:
            result = await asyncio.wait_for(coro, timeout=timeout_seconds)
            return result
        except asyncio.TimeoutError:
            self.timed_out = True
            self.cancel_event.set()
            logger.error(
                f"Timeout enforced on '{label}' after {timeout_seconds}s — "
                f"coroutine cancelled"
            )
            return None
        except asyncio.CancelledError:
            # Propagate cancellation (e.g., pipeline-level cancel)
            self.cancel_event.set()
            logger.warning(f"'{label}' was externally cancelled")
            raise
        except Exception:
            # Let the caller handle agent exceptions; don't swallow them.
            raise
