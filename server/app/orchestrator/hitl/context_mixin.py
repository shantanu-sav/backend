"""
HITL Context Mixin (HumanLoopHelper)
=====================================

Drop-in helper that agents access via ``context.ask_human``.

Uses **LangGraph's built-in ``interrupt()``** to pause the graph and
wait for user input.  The pipeline resumes when the API route calls
``graph.ainvoke(Command(resume=value), config)`` with the thread_id.

Provides high-level convenience methods:

- ``ask()``       — generic interrupt (any kind)
- ``confirm()``   — yes/no gate
- ``choose()``    — pick from options
- ``ask_text()``  — free-form text input
- ``review()``    — artefact review checkpoint
- ``approve()``   — high-priority approval gate

Each method is a one-liner in agent code::

    approved = await context.ask_human.confirm(
        "Deploy to production?",
        description="Version 2.3.1 will go live.",
    )
    if not approved:
        return {"status": "aborted_by_user"}
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langgraph.types import interrupt

from .manager import human_loop_manager
from .models import InterruptKind, InterruptPriority, InterruptResponse
from ..events.models import AgentEvent, EventType
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class HumanLoopHelper:
    """
    Agent-facing HITL helper — pre-filled with session context.

    Instantiated lazily inside ``AgentContext.ask_human`` property.
    Every method uses **LangGraph ``interrupt()``** to pause the graph.

    When ``interrupt()`` is called, LangGraph:
    1. Persists current state via the dual-layer checkpointer
       (Redis for fast access + PostgreSQL for durability).
    2. Returns from ``graph.ainvoke()`` with the interrupt data.
    3. The API endpoint picks up the interrupt and shows it to the user.
    4. When the user responds, the API calls
       ``graph.ainvoke(Command(resume=value), config)``
       and the graph resumes from exactly where it paused.

    Args:
        session_id:  Current orchestrator session.
        agent_name:  The agent that is asking.
        emitter:     Optional SSEEmitter for real-time events.
    """

    def __init__(
        self,
        session_id: str,
        agent_name: str,
        emitter: Any | None = None,
        is_resuming: bool = False,
    ) -> None:
        self._session_id = session_id
        self._agent_name = agent_name
        self._emitter = emitter
        self._is_resuming = is_resuming

    # ------------------------------------------------------------------
    # Generic ask  (full control)
    # ------------------------------------------------------------------

    async def ask(
        self,
        kind: InterruptKind,
        title: str,
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.NORMAL,
        options: List[str] | None = None,
        default_value: Any = None,
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> InterruptResponse:
        """
        Send an interrupt request and pause the graph until the user responds.

        Uses LangGraph's ``interrupt()`` — the graph state is persisted
        to both Redis (fast) and PostgreSQL (durable) via the dual-layer
        checkpointer, and the pipeline yields control.  The user submits
        a response via the REST API which calls ``Command(resume=value)``.

        Args:
            kind:             Category of input requested.
            title:            Short summary for the dialog header.
            description:      Detailed explanation text.
            priority:         Urgency level.
            options:          Selectable options (for CHOICE kind).
            default_value:    Fallback if auto-resolved on timeout.
            timeout_seconds:  Override the computed effective timeout.
            metadata:         Extra data forwarded to the client.

        Returns:
            ``InterruptResponse`` — inspect ``.value`` for the answer
            and ``.auto_resolved`` to check if it was a timeout default.
        """
        # ── Resume fast-path ──
        # On resume, LangGraph re-executes the node from the top.
        # The interrupt is already resolved in Redis.  Return the
        # resolved value directly — no interrupt(), no tracking, no SSE.
        # This works for ANY agent that calls ask(), not just research.
        if self._is_resuming:
            existing = await human_loop_manager.get_all_for_session(self._session_id)
            resolved = next(
                (s for s in existing
                 if s.request.agent_name == self._agent_name
                 and s.is_terminal()),
                None,
            )
            if resolved and resolved.response:
                logger.info(
                    f"HITL resume fast-path: returning resolved value "
                    f"for {self._agent_name}"
                )
                return InterruptResponse(
                    interrupt_id=resolved.request.interrupt_id,
                    value=resolved.response.value,
                    auto_resolved=resolved.response.auto_resolved,
                )
            # Fallback: no resolved interrupt found — use default_value
            logger.warning(
                f"HITL resume fast-path: no resolved interrupt found "
                f"for {self._agent_name}, using default_value"
            )
            return InterruptResponse(
                interrupt_id=f"lg_{self._session_id}_{self._agent_name}",
                value=default_value,
                auto_resolved=True,
            )

        # ── First-run path: track + SSE + interrupt() ──
        interrupt_data = {
            "session_id": self._session_id,
            "agent_name": self._agent_name,
            "kind": kind.value,
            "priority": priority.value,
            "title": title,
            "description": description,
            "options": options or [],
            "default_value": default_value,
            "timeout_seconds": timeout_seconds,
            "metadata": metadata or {},
        }

        tracked_interrupt_id = f"lg_{self._session_id}_{self._agent_name}"
        try:
            tracked_interrupt_id = await human_loop_manager.track_interrupt(
                session_id=self._session_id,
                agent_name=self._agent_name,
                interrupt_data=interrupt_data,
            )
        except Exception as e:
            logger.warning(f"Failed to track HITL interrupt in Redis: {e}")

        interrupt_data["interrupt_id"] = tracked_interrupt_id

        if self._emitter:
            try:
                event = AgentEvent(
                    event_type=EventType.APPROVAL_REQUEST,
                    session_id=self._session_id,
                    agent_name=self._agent_name,
                    data=interrupt_data,
                )
                await self._emitter.emit(event)
                if event.event_id:
                    interrupt_data["last_event_id"] = event.event_id
            except Exception as e:
                logger.warning(f"Failed to emit HITL SSE event: {e}")

        logger.info(
            f"HITL interrupt: session={self._session_id} "
            f"agent={self._agent_name} kind={kind.value} title={title!r}"
        )

        # ── LangGraph interrupt() ──
        answer = interrupt(interrupt_data)

        # Build typed response from the resumed value
        response = InterruptResponse(
            interrupt_id=tracked_interrupt_id,
            value=answer,
            auto_resolved=False,
        )

        # Emit resolution SSE event + agent-resumed indicator
        if self._emitter:
            try:
                await self._emitter.emit(AgentEvent(
                    event_type=EventType.APPROVAL_RESOLVED,
                    session_id=self._session_id,
                    agent_name=self._agent_name,
                    data={
                        "kind": kind.value,
                        "value": answer,
                        "auto_resolved": False,
                    },
                ))
                await self._emitter.emit(AgentEvent(
                    event_type=EventType.PIPELINE_RESUMED,
                    session_id=self._session_id,
                    agent_name=self._agent_name,
                    data={
                        "message": f"Agent '{self._agent_name}' resumed after HITL response",
                    },
                ))
            except Exception as e:
                logger.warning(f"Failed to emit HITL resolved SSE event: {e}")

        return response

    # ------------------------------------------------------------------
    # Convenience: yes / no gate
    # ------------------------------------------------------------------

    async def confirm(
        self,
        title: str,
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.NORMAL,
        default: bool = True,
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> bool:
        """
        Ask a yes/no question.  Returns ``True`` if the user approved.

        Example::

            if await context.ask_human.confirm("Deploy to production?"):
                deploy()

        Args:
            title:           The question to ask.
            description:     Additional context.
            priority:        Urgency level.
            default:         Value if auto-resolved on timeout.
            timeout_seconds: Override timeout.
            metadata:        Extra client data.

        Returns:
            ``True`` if user approved, ``False`` otherwise.
        """
        response = await self.ask(
            kind=InterruptKind.CONFIRMATION,
            title=title,
            description=description,
            priority=priority,
            default_value=default,
            timeout_seconds=timeout_seconds,
            metadata=metadata,
        )
        return bool(response.value)

    # ------------------------------------------------------------------
    # Convenience: choose from options
    # ------------------------------------------------------------------

    async def choose(
        self,
        title: str,
        options: List[str],
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.NORMAL,
        default: str | None = None,
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> str:
        """
        Present a list of options and return the user's choice.

        Example::

            framework = await context.ask_human.choose(
                "Which CSS framework?",
                options=["Tailwind", "Bootstrap", "Vanilla CSS"],
                default="Tailwind",
            )

        Args:
            title:           The prompt displayed to the user.
            options:         List of selectable options.
            description:     Additional context.
            priority:        Urgency level.
            default:         Fallback option on timeout.
            timeout_seconds: Override timeout.
            metadata:        Extra client data.

        Returns:
            The selected option string.
        """
        response = await self.ask(
            kind=InterruptKind.CHOICE,
            title=title,
            options=options,
            description=description,
            priority=priority,
            default_value=default or (options[0] if options else None),
            timeout_seconds=timeout_seconds,
            metadata=metadata,
        )
        return str(response.value) if response.value is not None else ""

    # ------------------------------------------------------------------
    # Convenience: free-form text input
    # ------------------------------------------------------------------

    async def ask_text(
        self,
        title: str,
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.NORMAL,
        default: str = "",
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> str:
        """
        Request free-form text input from the user.

        Example::

            api_key = await context.ask_human.ask_text(
                "Enter your API key",
                description="Required for the payment gateway integration.",
            )

        Args:
            title:           The question / prompt.
            description:     Additional context.
            priority:        Urgency level.
            default:         Fallback text on timeout.
            timeout_seconds: Override timeout.
            metadata:        Extra client data.

        Returns:
            The user's text input.
        """
        response = await self.ask(
            kind=InterruptKind.TEXT_INPUT,
            title=title,
            description=description,
            priority=priority,
            default_value=default,
            timeout_seconds=timeout_seconds,
            metadata=metadata,
        )
        return str(response.value) if response.value is not None else ""

    # ------------------------------------------------------------------
    # Convenience: artefact review checkpoint
    # ------------------------------------------------------------------

    async def review(
        self,
        title: str,
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.NORMAL,
        default_approved: bool = True,
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> InterruptResponse:
        """
        Ask the user to review an artefact and approve or request changes.

        The ``metadata`` dict should contain the artefact data (code diff,
        deployment plan, etc.) so the client can render it.

        Example::

            response = await context.ask_human.review(
                "Review generated code",
                description="HTML + CSS for the landing page.",
                metadata={"code": generated_html, "language": "html"},
            )
            if not response.value:
                # User requested changes — response.value contains feedback
                ...

        Args:
            title:            Review dialog header.
            description:      Explanation of what's being reviewed.
            priority:         Urgency level.
            default_approved: Whether to auto-approve on timeout.
            timeout_seconds:  Override timeout.
            metadata:         Artefact data for the client to render.

        Returns:
            Full ``InterruptResponse`` — ``.value`` is True/False or
            a string with change requests.
        """
        return await self.ask(
            kind=InterruptKind.REVIEW,
            title=title,
            description=description,
            priority=priority,
            default_value=default_approved,
            timeout_seconds=timeout_seconds,
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Convenience: approval gate (alias for confirm with APPROVAL kind)
    # ------------------------------------------------------------------

    async def approve(
        self,
        title: str,
        *,
        description: str = "",
        priority: InterruptPriority = InterruptPriority.HIGH,
        default: bool = False,
        timeout_seconds: float | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> bool:
        """
        High-priority approval gate.  Defaults to rejecting on timeout.

        Use this for critical checkpoints (deployment, billing, deletion).

        Example::

            if await context.ask_human.approve(
                "Delete all user data?",
                priority=InterruptPriority.CRITICAL,
            ):
                delete_all()

        Args:
            title:           The approval question.
            description:     Additional context.
            priority:        Defaults to HIGH.
            default:         Value if auto-resolved (default False = safe).
            timeout_seconds: Override timeout.
            metadata:        Extra client data.

        Returns:
            ``True`` if approved, ``False`` otherwise.
        """
        response = await self.ask(
            kind=InterruptKind.APPROVAL,
            title=title,
            description=description,
            priority=priority,
            default_value=default,
            timeout_seconds=timeout_seconds,
            metadata=metadata,
        )
        return bool(response.value)
