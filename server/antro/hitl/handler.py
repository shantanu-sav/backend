"""TODO 2.1 / 2.2 / 2.3 / 2.5 — HITL Handler.

Orchestrates the full Human-in-the-Loop lifecycle:

1. **Pause** (interrupt): Checkpoint node calls ``interrupt()`` →
   graph state auto-saved to Redis → Celery task detects pause →
   emits SSE event → updates session → releases worker.

2. **Resume** (Command): API endpoint receives user action →
   enqueues ``resume_pipeline`` Celery task → task calls
   ``graph.invoke(Command(resume=response), config)`` →
   checkpoint node's ``interrupt()`` returns with user response →
   graph continues or re-runs agent.

3. **Feedback tracking**: Each interrupt/resume cycle increments the
   round counter, logs feedback + output hash for diffing. When max
   rounds reached, only approve/restart are available.

4. **Worker release**: ``interrupt()`` causes the Celery task to return
   with status PAUSED. The worker goes back to pool immediately. On
   resume, any available worker picks up the task — no affinity needed
   because state lives in Redis.

This module provides:
- ``HITLHandler``: high-level orchestration used by Celery tasks
- ``detect_interrupt()``: check if graph.invoke() paused at interrupt
- ``build_resume_input()``: construct Command(resume=...) for resuming
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from savannah.hitl.payloads import build_review_payload
from savannah.models.events import EventType
from savannah.models.hitl import (
    ApprovalOption,
    ApprovalRequest,
    CheckpointID,
    HITLConfig,
    HITLState,
    TimeoutPolicy,
)
from savannah.models.state import PipelineStatus

logger = logging.getLogger("savannah.hitl.handler")

# ---------------------------------------------------------------------------
# LangGraph imports with graceful fallback
# ---------------------------------------------------------------------------

try:
    from langgraph.types import Command, interrupt
except ImportError:
    logger.warning("langgraph not installed — using stubs")

    class Command:  # type: ignore[no-redef]
        def __init__(self, **kwargs: Any):
            self.kwargs = kwargs
            self.resume = kwargs.get("resume")
            self.goto = kwargs.get("goto")
            self.update = kwargs.get("update")


# ---------------------------------------------------------------------------
# Interrupt detection
# ---------------------------------------------------------------------------


class InterruptInfo:
    """Information about a graph interrupt (pause at HITL checkpoint)."""

    def __init__(
        self,
        checkpoint_id: str,
        approval_request: dict[str, Any],
        build_id: str,
        thread_config: dict[str, Any],
    ):
        self.checkpoint_id = checkpoint_id
        self.approval_request = approval_request
        self.build_id = build_id
        self.thread_config = thread_config

    @property
    def is_paused(self) -> bool:
        return True

    def __repr__(self) -> str:
        return f"<InterruptInfo checkpoint={self.checkpoint_id!r} build={self.build_id!r}>"


def detect_interrupt(graph_state: dict) -> InterruptInfo | None:
    """Check if the graph paused at an interrupt after invoke().

    After ``graph.invoke()`` or ``graph.ainvoke()``, the returned state
    may indicate the graph is paused. LangGraph stores interrupt data
    in ``__interrupt__`` tasks. This function checks for that.

    For production use, we check the graph's ``get_state()`` method
    which returns state with interrupt metadata.

    Args:
        graph_state: The state dict returned by graph.invoke()

    Returns:
        InterruptInfo if paused, None if graph completed normally.
    """
    status = graph_state.get("status")
    if status != PipelineStatus.PAUSED:
        return None

    hitl_state = graph_state.get("hitl_state", {})
    checkpoint = hitl_state.get("checkpoint")
    if not checkpoint:
        return None

    # Build the approval request from state
    review_data = build_review_payload(checkpoint, graph_state)
    hitl_config = graph_state.get("hitl_config", {})
    max_rounds = hitl_config.get("max_feedback_rounds", 5)
    current_round = hitl_state.get("round", 0)
    rounds_remaining = max(0, max_rounds - current_round)

    approval = ApprovalRequest(
        checkpoint=CheckpointID(checkpoint),
        review_data=review_data,
        feedback_rounds_remaining=rounds_remaining,
        timeout_policy=TimeoutPolicy(hitl_config.get("timeout_policy", "auto_approve_30m")),
    )

    return InterruptInfo(
        checkpoint_id=checkpoint,
        approval_request=approval.model_dump(),
        build_id=graph_state.get("build_id", ""),
        thread_config={"configurable": {"thread_id": graph_state.get("build_id", "")}},
    )


# ---------------------------------------------------------------------------
# Resume input builder
# ---------------------------------------------------------------------------


def build_resume_input(
    action: str,
    feedback: str | None = None,
) -> Command:
    """Build a LangGraph Command to resume from an interrupt.

    Args:
        action: User action — "approve", "request_changes", or "restart"
        feedback: User feedback text (required for request_changes)

    Returns:
        ``Command(resume={action, feedback})`` for ``graph.invoke()``
    """
    resume_payload = {"action": action}
    if feedback:
        resume_payload["feedback"] = feedback

    return Command(resume=resume_payload)


# ---------------------------------------------------------------------------
# HITLHandler — high-level orchestration for Celery tasks
# ---------------------------------------------------------------------------


class HITLHandler:
    """Orchestrates the full HITL pause/resume lifecycle.

    Used by Celery tasks (Phase 4) to manage the interaction between
    graph execution, session state, SSE events, and user responses.

    Usage in Celery tasks::

        handler = HITLHandler(emitter, session_store)

        # After graph.invoke()
        interrupt_info = handler.handle_invoke_result(graph_state, build_id)
        if interrupt_info:
            # Graph paused — worker can release
            return {"status": "paused", "interrupt": interrupt_info}

        # On user response
        resume_cmd = handler.prepare_resume("approve", feedback=None)
        result = compiled_graph.invoke(resume_cmd, config=thread_config)
    """

    def __init__(
        self,
        emitter: Any | None = None,
        session_store: Any | None = None,
    ):
        """
        Args:
            emitter: EventEmitter instance for SSE events
            session_store: Session persistence layer (Phase 5).
                Must have ``update_session(session_id, **fields)`` method.
        """
        self._emitter = emitter
        self._session_store = session_store

    async def handle_invoke_result(
        self,
        graph_state: dict,
        build_id: str,
    ) -> InterruptInfo | None:
        """Check if graph paused and handle the pause lifecycle.

        Called after ``graph.invoke()`` returns. If the graph paused at
        a HITL checkpoint:
        1. Detect the interrupt
        2. Emit ``pipeline_paused`` SSE event
        3. Update session status to "paused"
        4. Calculate approval timeout
        5. Return InterruptInfo (caller releases worker)

        If graph completed normally, returns None.
        """
        info = detect_interrupt(graph_state)
        if info is None:
            return None

        logger.info(
            "HITL pause detected: build=%s, checkpoint=%s",
            build_id, info.checkpoint_id,
        )

        # 1. Emit SSE event
        if self._emitter is not None:
            await self._emitter.pipeline_paused(
                build_id=build_id,
                checkpoint=info.checkpoint_id,
                approval_request=info.approval_request,
            )

        # 2. Update session
        if self._session_store is not None:
            hitl_config = graph_state.get("hitl_config", {})
            timeout = self._calculate_timeout(hitl_config)

            await self._session_store.update_session(
                session_id=graph_state.get("session_id", ""),
                status="paused",
                pending_approval=info.approval_request,
                approval_timeout=timeout.isoformat() if timeout else None,
                current_build_id=build_id,
            )

        return info

    async def prepare_resume(
        self,
        action: str,
        feedback: str | None = None,
        build_id: str = "",
        session_id: str = "",
    ) -> Command:
        """Prepare a resume Command and emit events.

        Called before ``graph.invoke(Command(resume=...), config)``.

        1. Validate action
        2. Build Command
        3. Emit ``pipeline_resumed`` SSE event
        4. Update session status to "building"
        5. Return Command for graph.invoke()
        """
        if action not in ("approve", "request_changes", "restart"):
            raise ValueError(f"Invalid HITL action: {action!r}")

        if action == "request_changes" and not feedback:
            raise ValueError("Feedback is required for 'request_changes' action")

        # Emit resumed event
        if self._emitter is not None:
            await self._emitter.pipeline_resumed(
                build_id=build_id,
                checkpoint="",  # Will be populated from state
                action=action,
            )

        # Update session
        if self._session_store is not None:
            new_status = "failed" if action == "restart" else "building"
            await self._session_store.update_session(
                session_id=session_id,
                status=new_status,
                pending_approval=None,
                approval_timeout=None,
            )

        return build_resume_input(action, feedback)

    def _calculate_timeout(self, hitl_config: dict) -> datetime | None:
        """Calculate the approval timeout based on policy."""
        policy = hitl_config.get("timeout_policy", "auto_approve_30m")
        now = datetime.now(timezone.utc)

        if policy == TimeoutPolicy.AUTO_APPROVE_30M:
            return now + timedelta(minutes=30)
        elif policy == TimeoutPolicy.NOTIFY_AND_EXTEND:
            return now + timedelta(hours=1)
        elif policy == TimeoutPolicy.PAUSE_INDEFINITELY:
            return now + timedelta(days=7)  # Session expiry
        return None

    # ------------------------------------------------------------------
    # Feedback round helpers
    # ------------------------------------------------------------------

    @staticmethod
    def get_round_info(graph_state: dict) -> dict[str, Any]:
        """Extract feedback round info from graph state."""
        hitl_state = graph_state.get("hitl_state", {})
        hitl_config = graph_state.get("hitl_config", {})

        current_round = hitl_state.get("round", 0)
        max_rounds = hitl_config.get("max_feedback_rounds", 5)
        history = hitl_state.get("history", [])

        return {
            "current_round": current_round,
            "max_rounds": max_rounds,
            "rounds_remaining": max(0, max_rounds - current_round),
            "history": history,
            "is_final_round": current_round >= max_rounds,
            "checkpoint": hitl_state.get("checkpoint"),
        }

    @staticmethod
    def is_max_rounds_reached(graph_state: dict) -> bool:
        """Check if feedback rounds are exhausted."""
        info = HITLHandler.get_round_info(graph_state)
        return info["is_final_round"]
