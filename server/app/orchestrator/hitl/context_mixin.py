"""
HITL Context Mixin (HumanLoopHelper)
=====================================

Drop-in helper that agents access via ``context.ask_human``.

Provides high-level convenience methods that hide the manager's
lower-level API:

- ``ask()``       — generic interrupt (any kind)
- ``confirm()``   — yes/no gate
- ``choose()``    — pick from options
- ``ask_text()``  — free-form text input
- ``review()``    — artefact review checkpoint

Each method is a one-liner in agent code::

    approved = await context.ask_human.confirm(
        "Deploy to production?",
        description="Version 2.3.1 will go live.",
    )
    if not approved:
        return {"status": "aborted_by_user"}
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .manager import human_loop_manager
from .models import InterruptKind, InterruptPriority, InterruptResponse

logger = logging.getLogger(__name__)


class HumanLoopHelper:
    """
    Agent-facing HITL helper — pre-filled with session context.

    Instantiated lazily inside ``AgentContext.ask_human`` property.
    Every method delegates to the singleton ``HumanLoopManager``
    with session_id, agent_name, and emitter already bound.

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
    ) -> None:
        self._session_id = session_id
        self._agent_name = agent_name
        self._emitter = emitter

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
        Send an interrupt request and wait for the user's response.

        This is the universal entry point — all other methods (``confirm``,
        ``choose``, ``ask_text``, ``review``) are thin wrappers around it.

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
        return await human_loop_manager.request_interrupt(
            session_id=self._session_id,
            agent_name=self._agent_name,
            kind=kind,
            title=title,
            description=description,
            priority=priority,
            options=options,
            default_value=default_value,
            timeout_seconds=timeout_seconds,
            metadata=metadata,
            emitter=self._emitter,
        )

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
