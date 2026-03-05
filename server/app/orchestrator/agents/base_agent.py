"""
Base Agent (LangGraph-Based)
================================

Abstract base class that every agent **must** subclass.

All agents are now **LangGraph-based** using StateGraph execution.

Responsibilities of a concrete agent:
    1. Declare ``name``, ``description``, ``version``, ``timeout_seconds``.
    2. Declare ``preferred_llm`` and ``fallback_llms`` for multi-model support.
    3. Implement ``build_graph(context)`` to return a compiled LangGraph StateGraph.
    4. Optionally declare ``graph_state_class`` for typed state.
    5. Optionally override ``validate_input`` / ``on_cancel``.

LangGraph Integration:
    Every agent must implement ``build_graph()`` which returns a compiled
    LangGraph StateGraph. The orchestrator:
    - Calls ``build_graph(context)`` once per agent execution
    - Invokes the graph with initial state containing session info
    - Extracts the final state as the agent's output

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
    - Your graph's final state becomes the agent output (wrapped in AgentResult).
    - Raise exceptions in graph nodes to signal failure (orchestrator catches them).
    - For long-running work, emit events via ``context['emitter']``.
    - Use ``self.call_llm()`` / ``self.stream_llm()`` for LLM calls — do NOT
      instantiate your own model clients.

See AGENT_DEVELOPMENT_GUIDE.md in this directory for the full developer guide.
"""

from __future__ import annotations

import abc
import asyncio
import logging
from enum import StrEnum
from typing import Any, Dict, Iterator, List, Optional, Tuple, TypedDict

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# LLM Configuration Type
# ---------------------------------------------------------------------------

class LLMConfig(TypedDict):
    """
    Configuration for an LLM provider and model.
    
    Attributes:
        llm_type: Provider type ('openai', 'anthropic', 'google', etc.)
        model_name: Specific model identifier (e.g., 'gpt-4o', 'claude-3-5-sonnet-20241022')
    """
    llm_type: str
    model_name: str


# ---------------------------------------------------------------------------
# Agent Type Enum
# ---------------------------------------------------------------------------

class AgentType(StrEnum):
    """
    The five execution strategies for agents.
    
    - SINGLE_PASS: One LLM call → structured output → done
    - SHALLOW_REACT: Tool loop with max iterations, hard timeout
    - TEMPLATE_BACKED: Template match first, AI fallback
    - DETERMINISTIC: Pure code execution, zero AI
    - DEEPAGENT: Deep reasoning with multiple thought iterations
    """
    
    SINGLE_PASS = "single_pass"
    SHALLOW_REACT = "shallow_react"
    TEMPLATE_BACKED = "template_backed"
    DETERMINISTIC = "deterministic"
    DEEPAGENT = "deepagent"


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

    @property
    def phases(self):
        """
        Return a helper for accessing phase context management.
        
        Provides convenient access to the phase_context_manager singleton
        with pre-filled project/user context.
        
        Usage::
        
            # Fetch upstream phase contexts
            upstream = await context.phases.fetch_dependencies(AgentPhase.FRONTEND)
            
            # Store current phase output
            await context.phases.store(AgentPhase.FRONTEND, result_data)
            
            # Fetch specific phase
            design = await context.phases.fetch(AgentPhase.DESIGN)
        """
        if "_phase_helper" not in self:
            from app.orchestrator.phases import phase_context_manager
            
            # Create a helper that pre-fills project_uid, user_id, workspace_id
            class PhaseHelper:
                def __init__(self, context: AgentContext):
                    self._context = context
                    self._manager = phase_context_manager
                
                async def fetch(self, phase: str) -> Dict[str, Any]:
                    """Fetch a specific phase context."""
                    return await self._manager.fetch_phase_context(
                        project_uid=self._context.project_uid,
                        phase=phase,
                        user_id=self._context.user_id,
                        workspace_id=self._context.get("metadata", {}).get("workspace_id"),
                    )
                
                async def fetch_dependencies(
                    self,
                    phase: str,
                    include_current: bool = False
                ) -> Dict[str, Dict[str, Any]]:
                    """Fetch phase context with all dependencies."""
                    return await self._manager.fetch_context_with_dependencies(
                        project_uid=self._context.project_uid,
                        phase=phase,
                        user_id=self._context.user_id,
                        workspace_id=self._context.get("metadata", {}).get("workspace_id"),
                        include_current=include_current,
                    )
                
                async def store(
                    self,
                    phase: str,
                    context_data: Dict[str, Any],
                    agent_name: str,
                    metadata: Dict[str, Any] = None,
                ) -> bool:
                    """Store phase context."""
                    return await self._manager.store_phase_context(
                        project_uid=self._context.project_uid,
                        phase=phase,
                        context_data=context_data,
                        agent_name=agent_name,
                        user_id=self._context.user_id,
                        workspace_id=self._context.get("metadata", {}).get("workspace_id"),
                        metadata=metadata,
                    )
                
                async def fetch_all(self) -> Dict[str, Dict[str, Any]]:
                    """Fetch all phase contexts for this project."""
                    return await self._manager.get_all_phase_contexts(
                        project_uid=self._context.project_uid,
                        user_id=self._context.user_id,
                        workspace_id=self._context.get("metadata", {}).get("workspace_id"),
                    )
            
            self["_phase_helper"] = PhaseHelper(self)
        return self["_phase_helper"]

    @property
    def ask_human(self):
        """
        Return a helper for requesting human-in-the-loop input.

        Provides convenient one-call methods to pause the pipeline and
        wait for user input, with the session context pre-filled.

        Usage::

            # Yes/No gate
            approved = await context.ask_human.confirm("Deploy to production?")

            # Pick from options
            choice = await context.ask_human.choose(
                "Which framework?", ["React", "Vue", "Svelte"],
            )

            # Free-form text
            key = await context.ask_human.ask_text("Enter API key")

            # Full control
            response = await context.ask_human.ask(
                kind=InterruptKind.REVIEW,
                title="Review generated code",
                metadata={"code": html},
            )
        """
        if "_ask_human_helper" not in self:
            from app.orchestrator.hitl import HumanLoopHelper

            self["_ask_human_helper"] = HumanLoopHelper(
                session_id=self.session_id,
                agent_name=self.get("current_agent", "unknown"),
                emitter=self.get("emitter"),
            )
        return self["_ask_human_helper"]

    @property
    def ctx(self):
        """
        Return a helper for dual-layer context access (Redis L1 + Postgres L2).

        This is the recommended way for agents to read upstream context
        and write their own output. Reads are sub-millisecond from Redis;
        writes are durable to both Redis and Postgres.

        Usage::

            # Read single upstream phase
            design = await context.ctx.read("design")

            # Read current phase + all upstream dependencies
            upstream = await context.ctx.read_deps("frontend")

            # Write current agent's output (auto-called by graph_builder,
            # but agents can call explicitly for intermediate results)
            await context.ctx.write("frontend", result_data)

            # Read all available phases
            all_phases = await context.ctx.read_all()

            # Get full snapshot with metadata
            snapshot = await context.ctx.snapshot()
        """
        if "_ctx_helper" not in self:
            from app.orchestrator.context import context_service
            from app.orchestrator.utils.trace import TraceContextLogger

            _ctx_logger = TraceContextLogger(__name__ + ".ContextHelper")

            class ContextHelper:
                """Pre-fills project/user context for OrchestratorContextService calls."""

                def __init__(self, agent_context: AgentContext):
                    self._context = agent_context
                    self._service = context_service

                @property
                def _workspace_id(self) -> Optional[int]:
                    return self._context.get("metadata", {}).get("workspace_id")

                async def read(self, phase: str) -> Dict[str, Any]:
                    """Read a single phase context (Redis L1 → Postgres L2 fallback)."""
                    try:
                        return await self._service.read_phase(
                            project_uid=self._context.project_uid,
                            phase=phase,
                            user_id=self._context.user_id,
                            workspace_id=self._workspace_id,
                        )
                    except Exception as exc:
                        _ctx_logger.error(
                            f"ctx.read({phase!r}) failed: {exc}",
                            extra={
                                "phase": phase,
                                "project_uid": self._context.project_uid,
                                "error_type": type(exc).__name__,
                            },
                        )
                        return {}

                async def read_deps(
                    self, phase: str, include_current: bool = False,
                ) -> Dict[str, Dict[str, Any]]:
                    """Read phase + all upstream dependency contexts."""
                    try:
                        return await self._service.read_with_dependencies(
                            project_uid=self._context.project_uid,
                            phase=phase,
                            user_id=self._context.user_id,
                            workspace_id=self._workspace_id,
                            include_current=include_current,
                        )
                    except Exception as exc:
                        _ctx_logger.error(
                            f"ctx.read_deps({phase!r}) failed: {exc}",
                            extra={
                                "phase": phase,
                                "project_uid": self._context.project_uid,
                                "error_type": type(exc).__name__,
                            },
                        )
                        return {}

                async def write(
                    self,
                    phase: str,
                    data: Dict[str, Any],
                    agent_name: Optional[str] = None,
                ) -> bool:
                    """Write phase context to Redis L1 + Postgres L2."""
                    resolved_agent = agent_name or self._context.get("current_agent", "unknown")
                    try:
                        return await self._service.write_phase(
                            project_uid=self._context.project_uid,
                            phase=phase,
                            data=data,
                            agent_name=resolved_agent,
                            user_id=self._context.user_id,
                            workspace_id=self._workspace_id,
                            session_id=self._context.session_id,
                        )
                    except Exception as exc:
                        _ctx_logger.error(
                            f"ctx.write({phase!r}) failed: {exc}",
                            extra={
                                "phase": phase,
                                "project_uid": self._context.project_uid,
                                "agent": resolved_agent,
                                "error_type": type(exc).__name__,
                            },
                        )
                        return False

                async def read_all(self) -> Dict[str, Dict[str, Any]]:
                    """Read all phase contexts for this project."""
                    try:
                        return await self._service.read_all(
                            project_uid=self._context.project_uid,
                            user_id=self._context.user_id,
                            workspace_id=self._workspace_id,
                        )
                    except Exception as exc:
                        _ctx_logger.error(
                            f"ctx.read_all() failed: {exc}",
                            extra={
                                "project_uid": self._context.project_uid,
                                "error_type": type(exc).__name__,
                            },
                        )
                        return {}

                async def snapshot(self):
                    """Get full AgentContextSnapshot with metadata."""
                    try:
                        return await self._service.get_snapshot(
                            project_uid=self._context.project_uid,
                            user_id=self._context.user_id,
                            workspace_id=self._workspace_id,
                        )
                    except Exception as exc:
                        _ctx_logger.error(
                            f"ctx.snapshot() failed: {exc}",
                            extra={
                                "project_uid": self._context.project_uid,
                                "error_type": type(exc).__name__,
                            },
                        )
                        from app.orchestrator.context.models import AgentContextSnapshot
                        return AgentContextSnapshot(
                            project_uid=self._context.project_uid,
                        )

            self["_ctx_helper"] = ContextHelper(self)
        return self["_ctx_helper"]

    def get_agent_output(self, agent_name: str) -> Dict[str, Any]:
        """Get the output of a previously executed agent."""
        return self.get("agent_outputs", {}).get(agent_name, {})


# ---------------------------------------------------------------------------
# Base Agent
# ---------------------------------------------------------------------------

class BaseAgent(abc.ABC):
    """
    Abstract base class for all orchestrator agents (LangGraph-based).

    Subclass, implement ``build_graph()``, and register in ``agents/__init__.py``
    using ``agent_factory.register("agent_name", MyAgent)``.

    LangGraph Integration:
        ALL agents must implement ``build_graph()`` to return a compiled
        LangGraph StateGraph. The orchestrator invokes your graph with
        initial state containing session info, and extracts the final
        state as your agent's output.

    Multi-Model:
        Override ``preferred_model`` and ``fallback_models`` to control
        which LLM providers your agent uses. Then call the helper
        methods ``call_llm()`` or ``stream_llm()`` inside your graph nodes.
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

    @property
    def agent_type(self) -> AgentType:
        """
        The execution strategy for this agent.
        
        Override this to specify which type of agent this is:
        - SINGLE_PASS: One LLM call with structured output
        - SHALLOW_REACT: Tool-use loop with iteration limit
        - TEMPLATE_BACKED: Template matching with AI fallback
        - DETERMINISTIC: Pure code execution, no AI
        - DEEPAGENT: Deep reasoning with multiple thought iterations
        
        Default is SINGLE_PASS.
        """
        return AgentType.SINGLE_PASS

    # ------------------------------------------------------------------
    # LangGraph State & Graph Building
    # ------------------------------------------------------------------

    @property
    def graph_state_class(self) -> Optional[type]:
        """
        Return the TypedDict / Pydantic model that represents your
        LangGraph state.

        Override this to provide type safety for your graph state.
        Returns ``None`` if you're using a plain dict state.

        Example::

            from typing import TypedDict

            class MyAgentState(TypedDict):
                prompt: str
                analysis: str
                result: dict

            @property
            def graph_state_class(self):
                return MyAgentState
        """
        return None

    @abc.abstractmethod
    def build_graph(self, context: "AgentContext") -> Any:
        """
        Build and return a **compiled** LangGraph StateGraph.

        This is the core method every agent must implement. The orchestrator
        calls this once, then invokes the graph::

            graph = agent.build_graph(context)
            result = await graph.ainvoke(initial_state)

        Your graph receives initial state containing::

            {
                "prompt": str,
                "session_id": str,
                "project_uid": str,
                "user_id": int,
                "agent_outputs": dict,  # outputs from previous agents
                "metadata": dict,
            }

        Your graph's final state is returned as the agent output.

        Args:
            context: The agent context (for accessing emitter, model_manager,
                     memory, etc. when building your graph nodes).

        Returns:
            A compiled LangGraph ``StateGraph`` (the result of
            ``StateGraph(...).compile()``).

        Example::

            def build_graph(self, context):
                from langgraph.graph import StateGraph, END

                workflow = StateGraph(MyAgentState)
                workflow.add_node("analyze", self._analyze_node)
                workflow.add_node("generate", self._generate_node)
                workflow.set_entry_point("analyze")
                workflow.add_edge("analyze", "generate")
                workflow.add_edge("generate", END)

                return workflow.compile()
        """
        ...

    # ------------------------------------------------------------------
    # Multi-model configuration
    # ------------------------------------------------------------------

    @property
    @abc.abstractmethod
    def preferred_llm(self) -> LLMConfig:
        """
        Primary LLM configuration for this agent.

        Returns a dict with 'llm_type' and 'model_name'.
        
        Example::
        
            @property
            def preferred_llm(self) -> LLMConfig:
                return {"llm_type": "openai", "model_name": "gpt-4o"}
        
        Supported llm_type values: ``"openai"``, ``"anthropic"``, ``"google"``.
        New providers can be added in ``app.utils.model_manager``.
        """
        pass

    @property
    def fallback_llms(self) -> List[LLMConfig]:
        """
        Ordered fallback list if the preferred LLM is unavailable.

        Example::

            @property
            def fallback_llms(self) -> List[LLMConfig]:
                return [
                    {"llm_type": "anthropic", "model_name": "claude-3-5-sonnet-20241022"},
                    {"llm_type": "openai", "model_name": "gpt-4o-mini"}
                ]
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
            model:   Override llm_type for this call (e.g., "openai").
                     Defaults to ``self.preferred_llm['llm_type']``.

        Returns:
            (content, model_used, metadata_dict)
        """
        mm = context.model_manager
        # Extract llm_type and model_name from preferred_llm config, or use override for llm_type
        llm_type = model or self.preferred_llm["llm_type"]
        model_name = self.preferred_llm["model_name"] if not model else None
        return mm.generate_with_fallback(prompt, preferred_model=llm_type, model_name=model_name)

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
            model:   Override llm_type for this call.

        Returns:
            An iterator yielding string chunks.
        """
        mm = context.model_manager
        # Extract llm_type and model_name from preferred_llm config, or use override for llm_type
        llm_type = model or self.preferred_llm["llm_type"]
        model_name = self.preferred_llm["model_name"] if not model else None
        return mm.stream_with_fallback(prompt, preferred_model=llm_type, model_name=model_name)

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
    # Helper: Create graph nodes that can access context
    # ------------------------------------------------------------------

    def create_node_with_context(
        self,
        context: AgentContext,
        node_fn: callable,
    ) -> callable:
        """
        Wrap a node function to inject agent context.

        LangGraph nodes receive only the state dict. Use this helper to
        create nodes that can also access the agent context (for emitter,
        model_manager, memory, etc.).

        Args:
            context: The agent context.
            node_fn: A function ``async def node(state, context) -> dict``.

        Returns:
            A wrapped function ``async def node(state) -> dict`` that
            LangGraph can call.

        Example::

            async def my_node(state, context):
                # Can access both state and context
                prompt = state["prompt"]
                await context.emitter.emit_progress(...)
                result = await self.acall_llm(context, prompt)
                return {"result": result}

            workflow.add_node("process",
                self.create_node_with_context(context, my_node))
        """
        async def wrapper(state):
            return await node_fn(state, context)
        return wrapper

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        llm_info = f"{self.preferred_llm['llm_type']}/{self.preferred_llm['model_name']}"
        return (
            f"<{self.__class__.__name__} name={self.name!r} type={self.agent_type.value} "
            f"v{self.version} llm={llm_info!r}>"
        )
