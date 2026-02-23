"""
Base Agent
==========

Abstract base class that every agent **must** subclass.

Responsibilities of a concrete agent:
    1. Declare ``name``, ``description``, ``version``, ``timeout_seconds``.
    2. Declare ``preferred_model`` and ``fallback_models`` for multi-model support.
    3. Implement ``async execute(context) -> dict``.
    4. Optionally override ``validate_input`` / ``on_cancel``.

Agent Types:
    - **simple** (default): Override ``execute()`` directly.
    - **graph** (LangGraph): Override ``build_graph()`` to return a compiled
      LangGraph ``StateGraph``.  The orchestrator invokes the graph automatically.

Context Management:
    Agents can access conversation memory and project context via
    ``context.memory`` — an ``AgentContextManager`` that wraps the
    existing MemoryService and ContextHistoryService.

Multi-Model Support:
    Every agent can declare which LLM provider it prefers and a fallback chain.
    The base class provides helper methods ``call_llm()`` and ``stream_llm()``
    that use the project's ModelManager with automatic fallback.

Convention:
    - Agent names use snake_case and are globally unique.
    - Return a plain dict from execute(); the orchestrator wraps it in AgentResult.
    - Raise exceptions to signal failure (the orchestrator catches them).
    - For long-running work, periodically call
      ``await context['emitter'].emit_progress(...)`` to report progress.
    - Use ``self.call_llm()`` / ``self.stream_llm()`` for LLM calls — do NOT
      instantiate your own model clients.

See AGENT_DEVELOPMENT_GUIDE.md in this directory for the full developer guide.
"""

from __future__ import annotations

import abc
import asyncio
import logging
from typing import Any, Dict, Iterator, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent Context Manager  (memory + project context for agents)
# ---------------------------------------------------------------------------

class AgentContextManager:
    """
    Provides agents with access to conversation memory and project context.

    Wraps the existing ``ConversationMemoryService`` and
    ``ContextHistoryService`` so agents can read/write context without
    importing service internals.

    Usage inside an agent::

        memory = context.memory

        # Read conversation history
        history = await memory.get_conversation_history()

        # Read a specific context phase
        business = await memory.get_context_phase("business")

        # Save a new context phase
        await memory.save_context_phase("code_plan", plan_dict)

        # Get full project context (all phases merged)
        full_ctx = await memory.get_full_context()
    """

    def __init__(
        self,
        project_uid: str,
        user_id: int,
        workspace_id: int | None = None,
    ) -> None:
        self.project_uid = project_uid
        self.user_id = user_id
        self.workspace_id = workspace_id

        # Lazy-loaded service references (avoid import at module level)
        self._memory_service = None
        self._context_history_service = None

    # -- lazy service accessors -------------------------------------------

    def _get_memory_service(self):
        if self._memory_service is None:
            from app.services.v1.memory_service import memory_service
            self._memory_service = memory_service
        return self._memory_service

    def _get_context_history_service(self):
        if self._context_history_service is None:
            from app.services.v1.context_history_service import context_history_service
            self._context_history_service = context_history_service
        return self._context_history_service

    # -- read operations --------------------------------------------------

    async def get_conversation_history(
        self,
        phase: str | None = None,
        max_messages: int = 16,
    ) -> List[Dict[str, Any]]:
        """
        Return recent conversation messages for this project.

        Args:
            phase:  Optional memory phase (e.g. "business", "chat").
            max_messages:  Cap on messages returned.

        Returns:
            List of message dicts ``[{"role": ..., "content": ...}, ...]``.
        """
        svc = self._get_memory_service()
        loop = asyncio.get_running_loop()
        try:
            messages = await loop.run_in_executor(
                None,
                lambda: svc.get_context_window(
                    project_uid=self.project_uid,
                    user_id=self.user_id,
                    workspace_id=self.workspace_id,
                    phase=phase,
                ),
            )
            return messages[:max_messages] if messages else []
        except Exception as exc:
            logger.warning(f"AgentContextManager: failed to load history: {exc}")
            return []

    async def get_context_phase(self, phase: str) -> Dict[str, Any]:
        """
        Read a specific context phase (e.g. "business", "qa", "web").

        Returns:
            The phase data dict, or ``{}`` if not found.
        """
        svc = self._get_context_history_service()
        try:
            data = await svc.get_context_phase(
                project_uid=self.project_uid,
                user_id=self.user_id,
                workspace_id=self.workspace_id,
                phase=phase,
            )
            return data or {}
        except Exception as exc:
            logger.warning(f"AgentContextManager: failed to read phase '{phase}': {exc}")
            return {}

    async def get_full_context(self) -> Dict[str, Any]:
        """
        Retrieve the merged project context (all phases combined).

        Returns:
            ``{"business": {...}, "qa": {...}, ...}``
        """
        svc = self._get_context_history_service()
        try:
            data = await svc.get_context_history(
                project_uid=self.project_uid,
                user_id=self.user_id,
                workspace_id=self.workspace_id,
            )
            return data or {}
        except Exception as exc:
            logger.warning(f"AgentContextManager: failed to load full context: {exc}")
            return {}

    # -- write operations -------------------------------------------------

    async def save_context_phase(
        self,
        phase: str,
        data: Dict[str, Any],
    ) -> None:
        """
        Persist a context phase (e.g. "code_plan", "deployment").

        Args:
            phase:  Phase name (snake_case).
            data:   Arbitrary dict to store.
        """
        svc = self._get_context_history_service()
        try:
            await svc.save_context_phase(
                project_uid=self.project_uid,
                user_id=self.user_id,
                workspace_id=self.workspace_id,
                phase=phase,
                data=data,
            )
        except Exception as exc:
            logger.error(f"AgentContextManager: failed to save phase '{phase}': {exc}")
            raise

    async def add_message(
        self,
        role: str,
        content: str,
        phase: str | None = None,
    ) -> None:
        """
        Append a message to conversation memory.

        Args:
            role:     "human" or "ai".
            content:  Message text.
            phase:    Optional memory phase.
        """
        svc = self._get_memory_service()
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                None,
                lambda: svc.add_message(
                    project_uid=self.project_uid,
                    user_id=self.user_id,
                    workspace_id=self.workspace_id,
                    role=role,
                    content=content,
                    phase=phase,
                ),
            )
        except Exception as exc:
            logger.warning(f"AgentContextManager: failed to add message: {exc}")


# ---------------------------------------------------------------------------
# Agent Context
# ---------------------------------------------------------------------------

class AgentContext(dict):
    """
    Typed convenience wrapper around the context dict passed to agents.

    Agents receive this as their sole argument.  It behaves exactly like
    a dict but offers typed property accessors for common keys.
    """

    @property
    def session_id(self) -> str:
        return self["session_id"]

    @property
    def project_uid(self) -> str:
        return self["project_uid"]

    @property
    def user_id(self) -> int:
        return self["user_id"]

    @property
    def prompt(self) -> str:
        return self["prompt"]

    @property
    def emitter(self):
        """Return the SSEEmitter instance for emitting progress events."""
        return self["emitter"]

    @property
    def model_manager(self):
        """Return the ModelManager singleton for LLM calls."""
        return self["model_manager"]

    @property
    def memory(self) -> AgentContextManager:
        """
        Return the context manager for reading/writing conversation memory
        and project context.

        Lazily created on first access.
        """
        if "_memory_manager" not in self:
            self["_memory_manager"] = AgentContextManager(
                project_uid=self.project_uid,
                user_id=self.user_id,
                workspace_id=self.get("metadata", {}).get("workspace_id"),
            )
        return self["_memory_manager"]

    def get_agent_output(self, agent_name: str) -> Dict[str, Any]:
        """Get the output of a previously executed agent."""
        return self.get("agent_outputs", {}).get(agent_name, {})


# ---------------------------------------------------------------------------
# Base Agent
# ---------------------------------------------------------------------------

class BaseAgent(abc.ABC):
    """
    Abstract base class for all orchestrator agents.

    Subclass, implement ``execute()``, and register with
    ``agent_registry.register(MyAgent())``.

    Agent Types:
        - ``agent_type = "simple"`` (default): Override ``execute()`` directly.
        - ``agent_type = "graph"``: Override ``build_graph()`` to return a
          compiled LangGraph ``StateGraph``.  The orchestrator invokes the
          graph with the context as initial state.

    Multi-Model:
        Override ``preferred_model`` and ``fallback_models`` to control
        which LLM providers your agent uses.  Then call the helper
        methods ``call_llm()`` or ``stream_llm()`` inside ``execute()``.
    """

    # ------------------------------------------------------------------
    # Override these in subclasses
    # ------------------------------------------------------------------

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Unique snake_case identifier (e.g. 'intent_agent')."""
        ...

    @property
    def description(self) -> str:
        """Human-readable one-liner shown in the registry."""
        return ""

    @property
    def version(self) -> str:
        """Semver string.  Bump when behaviour changes."""
        return "1.0.0"

    @property
    def timeout_seconds(self) -> float:
        """Max wall-clock time before the orchestrator kills this agent."""
        return 60.0

    @property
    def agent_config(self) -> Dict[str, Any]:
        """Agent-specific configuration (surfaced in the registry)."""
        return {}

    # ------------------------------------------------------------------
    # Agent type  (simple vs LangGraph)
    # ------------------------------------------------------------------

    @property
    def agent_type(self) -> str:
        """
        Agent execution type.

        Returns:
            ``"simple"`` — Override ``execute()`` directly (default).
            ``"graph"``  — Override ``build_graph()`` to return a compiled
                           LangGraph graph.  The orchestrator will invoke
                           the graph with the agent context as initial state.
        """
        return "simple"

    @property
    def graph_state_class(self) -> Optional[type]:
        """
        (Graph agents only) Return the TypedDict / Pydantic model that
        represents the LangGraph state.

        Override this alongside ``build_graph()`` for graph-based agents.
        Returns ``None`` for simple agents.
        """
        return None

    def build_graph(self, context: "AgentContext") -> Any:
        """
        (Graph agents only) Build and return a **compiled** LangGraph graph.

        The orchestrator calls this once, then invokes the graph with::

            graph = agent.build_graph(context)
            result = await graph.ainvoke(initial_state)

        Override this when ``agent_type = "graph"``.
        Default raises ``NotImplementedError``.

        Args:
            context: The agent context (for wiring LLM models, tools, etc.).

        Returns:
            A compiled LangGraph ``StateGraph`` (the result of
            ``graph_builder.compile()``).
        """
        raise NotImplementedError(
            f"Agent '{self.name}' has agent_type='graph' but did not "
            f"implement build_graph().  Either override build_graph() or "
            f"set agent_type='simple' and override execute() instead."
        )

    # ------------------------------------------------------------------
    # Multi-model configuration
    # ------------------------------------------------------------------

    @property
    def preferred_model(self) -> str:
        """
        Primary LLM provider for this agent.

        Supported values (as of now): ``"openai"``, ``"claude"``.
        New providers can be added in ``app.utils.model_manager``.
        """
        return "openai"

    @property
    def fallback_models(self) -> List[str]:
        """
        Ordered fallback list if the preferred model is unavailable.

        Example::

            @property
            def fallback_models(self):
                return ["claude"]
        """
        return []

    # ------------------------------------------------------------------
    # LLM helper methods  (use these inside execute())
    # ------------------------------------------------------------------

    def call_llm(
        self,
        context: AgentContext,
        prompt: str,
        *,
        model: str | None = None,
    ) -> Tuple[str, str, Optional[Dict[str, Any]]]:
        """
        Synchronous LLM call with automatic provider fallback.

        Args:
            context: The agent context (provides model_manager).
            prompt:  The full prompt string to send.
            model:   Override model for this call.  Defaults to
                     ``self.preferred_model``.

        Returns:
            (content, model_used, metadata_dict)
        """
        mm = context.model_manager
        preferred = model or self.preferred_model
        return mm.generate_with_fallback(prompt, preferred_model=preferred)

    def stream_llm(
        self,
        context: AgentContext,
        prompt: str,
        *,
        model: str | None = None,
    ) -> Iterator[str]:
        """
        Streaming LLM call with automatic provider fallback.

        Args:
            context: The agent context (provides model_manager).
            prompt:  The full prompt string to send.
            model:   Override model for this call.

        Returns:
            An iterator yielding string chunks.
        """
        mm = context.model_manager
        preferred = model or self.preferred_model
        return mm.stream_with_fallback(prompt, preferred_model=preferred)

    async def acall_llm(
        self,
        context: AgentContext,
        prompt: str,
        *,
        model: str | None = None,
    ) -> Tuple[str, str, Optional[Dict[str, Any]]]:
        """
        Async wrapper around ``call_llm`` (runs in thread pool so the
        event loop is not blocked by synchronous LangChain calls).
        """
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, lambda: self.call_llm(context, prompt, model=model)
        )

    # ------------------------------------------------------------------
    # Lifecycle hooks
    # ------------------------------------------------------------------

    async def validate_input(self, context: AgentContext) -> None:
        """
        Optional pre-flight check.  Raise ``ValueError`` to abort execution
        before the agent is marked as RUNNING.

        Use this to verify required keys exist in ``context``, or that
        a previous agent's output is present.
        """
        pass

    async def on_cancel(self) -> None:
        """
        Called when the orchestrator cancels this agent (timeout or
        pipeline-level cancel).  Override to clean up resources
        (temp files, open connections, child processes, etc.).
        """
        pass

    # ------------------------------------------------------------------
    # Core execution  (must implement)
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Run the agent's logic.

        Args:
            context: An AgentContext dict containing session info, the user
                     prompt, outputs from previous agents, an SSE emitter,
                     and a model_manager for LLM calls.

        Returns:
            A dict of outputs.  This is stored in ``AgentResult.output``
            and made available to subsequent agents via
            ``context.get_agent_output("<your_agent_name>")``.

        Raises:
            Any exception to signal failure.  The orchestrator catches it,
            records it in ``AgentResult.error``, and emits an
            ``agent_failed`` SSE event.
        """
        ...

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} name={self.name!r} v{self.version} "
            f"model={self.preferred_model!r}>"
        )
