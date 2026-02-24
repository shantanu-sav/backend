"""TODO 2.7 — System-Initiated Interrupts.

Uses the same LangGraph ``interrupt()`` mechanism for non-checkpoint pauses.
These are triggered BY agents or BY the orchestrator when they need user input.

Three interrupt types:

1. **input_required**: Agent detects missing API key, credentials, or
   required configuration. Triggered inside agent node functions.

2. **scope_confirmation**: Change Analyzer determines an update affects
   8+ agents (large scope). Triggered pre-pipeline on the API server
   before enqueuing the partial_update task.

3. **clarification_needed**: Change Analyzer can't parse the user's
   request unambiguously. Triggered pre-pipeline on the API server
   (no worker allocated).

For interrupts inside the graph (input_required), we use the same
``interrupt()`` function. The checkpoint node detects ``REQUEST_INPUT``
from ErrorRouter and triggers the interrupt.

For pre-pipeline interrupts (scope_confirmation, clarification_needed),
no graph is running yet — these are handled by the API server directly
and communicated via SSE events.
"""

from __future__ import annotations

import logging
from typing import Any

from savannah.models.events import (
    ClarificationNeededEvent,
    InputRequiredEvent,
    ScopeConfirmationEvent,
)

logger = logging.getLogger("savannah.hitl.interrupts")

# ---------------------------------------------------------------------------
# LangGraph interrupt (for in-graph interrupts)
# ---------------------------------------------------------------------------

try:
    from langgraph.types import interrupt as _lg_interrupt
except ImportError:
    def _lg_interrupt(payload: Any) -> Any:  # type: ignore[misc]
        raise RuntimeError("interrupt() called but langgraph not installed")


# ---------------------------------------------------------------------------
# In-graph interrupt: input_required
# ---------------------------------------------------------------------------


def interrupt_for_input(
    agent_name: str,
    input_type: str,
    message: str,
    required_fields: list[str] | None = None,
    build_id: str = "",
) -> dict[str, Any]:
    """Trigger an in-graph interrupt when an agent needs user input.

    Called from inside a node function when the agent (or error router)
    determines that user input is needed to continue.

    Example: Frontend agent needs a Stripe API key for payment integration.

    Usage in node function::

        if missing_key:
            return interrupt_for_input(
                agent_name="frontend",
                input_type="api_key",
                message="Stripe API key needed for payment integration",
                required_fields=["stripe_publishable_key", "stripe_secret_key"],
                build_id=state["build_id"],
            )

    The interrupt payload is returned to the Celery task, which emits
    an ``input_required`` SSE event to the frontend.
    """
    payload = {
        "type": "input_required",
        "agent_name": agent_name,
        "input_type": input_type,
        "message": message,
        "required_fields": required_fields or [],
        "build_id": build_id,
    }

    logger.info(
        "System interrupt: input_required (agent=%s, type=%s)",
        agent_name, input_type,
    )

    # This suspends the graph — execution resumes when
    # graph.invoke(Command(resume=user_input)) is called
    user_input = _lg_interrupt(payload)

    # user_input contains the provided values
    # Return them as a state update that the agent can use on re-run
    return user_input


# ---------------------------------------------------------------------------
# Pre-pipeline interrupts (API server, no graph running)
# ---------------------------------------------------------------------------


class SystemInterruptHandler:
    """Handles pre-pipeline system interrupts on the API server.

    These interrupts happen BEFORE a graph is running — they're
    decisions about whether to start or how to scope a pipeline run.

    The handler emits SSE events and updates session state.
    The frontend presents the interrupt to the user, who responds
    via the appropriate API endpoint.
    """

    def __init__(self, emitter: Any | None = None, session_store: Any | None = None):
        self._emitter = emitter
        self._sessions = session_store

    async def request_scope_confirmation(
        self,
        build_id: str,
        session_id: str,
        affected_agents: list[str],
        change_summary: str,
        estimated_duration_seconds: int = 0,
    ) -> None:
        """Emit a scope_confirmation interrupt for large updates.

        Triggered when Change Analyzer determines an update affects
        many agents (typically 8+). User must confirm before the
        partial_update task is enqueued.

        The user responds via the approval endpoint:
        - confirm → enqueue partial_update with full agent list
        - reduce → re-analyze with narrower scope
        - cancel → abort the update
        """
        logger.info(
            "Scope confirmation: build=%s, %d agents affected",
            build_id, len(affected_agents),
        )

        if self._emitter is not None:
            await self._emitter.emit(
                ScopeConfirmationEvent(
                    build_id=build_id,
                    affected_agents=affected_agents,
                    estimated_duration_seconds=estimated_duration_seconds,
                    change_summary=change_summary,
                )
            )

        if self._sessions is not None:
            await self._sessions.update_session(
                session_id=session_id,
                status="paused",
                pending_approval={
                    "type": "scope_confirmation",
                    "affected_agents": affected_agents,
                    "change_summary": change_summary,
                    "estimated_duration_seconds": estimated_duration_seconds,
                },
            )

    async def request_clarification(
        self,
        build_id: str,
        session_id: str,
        question: str,
        options: list[str] | None = None,
    ) -> None:
        """Emit a clarification_needed interrupt for ambiguous requests.

        Triggered when the Change Analyzer can't determine what the user
        wants unambiguously. No worker is allocated for this — it's
        handled entirely on the API server.

        The user responds via the chat endpoint with a clarifying message,
        which triggers Change Analyzer again.
        """
        logger.info(
            "Clarification needed: build=%s, question=%s",
            build_id, question[:100],
        )

        if self._emitter is not None:
            await self._emitter.emit(
                ClarificationNeededEvent(
                    build_id=build_id,
                    question=question,
                    options=options or [],
                )
            )

        if self._sessions is not None:
            await self._sessions.update_session(
                session_id=session_id,
                status="discussing",  # Back to discussion mode
                pending_approval={
                    "type": "clarification_needed",
                    "question": question,
                    "options": options or [],
                },
            )

    async def request_input(
        self,
        build_id: str,
        session_id: str,
        input_type: str,
        message: str,
        required_fields: list[str] | None = None,
    ) -> None:
        """Emit an input_required event from outside the graph.

        Used when the API server detects missing configuration before
        starting a build (e.g., no domain configured, missing API keys
        in user settings).
        """
        logger.info(
            "Input required (pre-pipeline): build=%s, type=%s",
            build_id, input_type,
        )

        if self._emitter is not None:
            await self._emitter.emit(
                InputRequiredEvent(
                    build_id=build_id,
                    input_type=input_type,
                    message=message,
                    required_fields=required_fields or [],
                )
            )

        if self._sessions is not None:
            await self._sessions.update_session(
                session_id=session_id,
                status="paused",
                pending_approval={
                    "type": "input_required",
                    "input_type": input_type,
                    "message": message,
                    "required_fields": required_fields or [],
                },
            )


# ---------------------------------------------------------------------------
# Threshold constants
# ---------------------------------------------------------------------------

# Number of affected agents that triggers scope confirmation
SCOPE_CONFIRMATION_THRESHOLD = 8

# Estimated seconds per agent (rough, for UI display)
ESTIMATED_SECONDS_PER_AGENT = 15


def should_confirm_scope(affected_agents: list[str]) -> bool:
    """Determine if a scope confirmation interrupt is needed."""
    return len(affected_agents) >= SCOPE_CONFIRMATION_THRESHOLD


def estimate_update_duration(affected_agents: list[str]) -> int:
    """Estimate update duration in seconds for UI display."""
    return len(affected_agents) * ESTIMATED_SECONDS_PER_AGENT
