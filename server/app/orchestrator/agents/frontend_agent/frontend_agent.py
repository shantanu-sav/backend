"""
Frontend Agent — The Builder
=============================

Agent #5 in the Savannah Multi-Agent Pipeline.

Subclasses the orchestrator's BaseAgent and implements build_graph() to:
1. Parse upstream inputs (intent, blueprint, SEO, content)
2. Create an E2B sandbox
3. Run the ReAct executor (think → act → build check, max 2 iterations)
4. Collect output (files, build status, preview, diagnostics)
5. Tear down sandbox and return results

Model: Anthropic Claude Sonnet 4.5 (primary), Opus 4.5 (escalation on failure)
Timeout: 300 seconds (5 minutes)
Max Iterations: 2

The entire ReAct loop runs inside a single LangGraph node, since
the tool-calling loop is managed by our own ReActExecutor (not by
LangGraph's built-in ToolNode).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, TypedDict

from langgraph.graph import StateGraph, END

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from .errors import (
    FrontendErrorCode,
    create_frontend_error,
)
from .events import FrontendEventEmitter
from .guardrails import run_all_guardrails
from .prompts import (
    build_messages,
    extract_blueprint,
    extract_content_data,
    extract_intent_data,
    extract_seo_data,
)
from .react_executor import ExecutionResult, ReActExecutor
from .sandbox import SandboxManager, SandboxError

logger = logging.getLogger(__name__)

# Sandbox template for frontend development
E2B_TEMPLATE = "nextjs-developer"


# ---------------------------------------------------------------------------
# LangGraph State
# ---------------------------------------------------------------------------

class FrontendAgentState(TypedDict, total=False):
    """Typed state for the Frontend Agent's LangGraph."""

    # Input (injected by orchestrator)
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: dict
    metadata: dict

    # Output (populated by the build node)
    status: str
    build_success: bool
    files_created: list
    files_modified: list
    iterations_used: int
    escalated: bool
    model_used: str
    total_tool_calls: int
    preview_url: str
    screenshot_base64: str
    token_usage: dict
    guardrails: dict
    duration_ms: int
    repair_diagnostic: dict
    error: str


class FrontendAgent(BaseAgent):
    """
    The Builder — translates the architect's vision into production Next.js code.

    Receives the full design blueprint, SEO data, content, and database schema
    from upstream agents. Produces a complete, building Next.js 14 App Router
    project inside an E2B sandbox.

    Execution flow (inside a single LangGraph node):
        1. Parse inputs from agent_outputs (intent, design, SEO, content)
        2. Create E2B sandbox
        3. Build LLM messages (system prompt + upstream data)
        4. Run ReAct loop (max 2 iterations, model escalation on failure)
        5. Run guardrails (soft checks — logged, not blocking)
        6. Collect results and tear down sandbox
    """

    # ------------------------------------------------------------------
    # BaseAgent Properties
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "frontend_agent"

    @property
    def description(self) -> str:
        return (
            "The Builder — generates production Next.js 14 frontend code "
            "from design blueprints, SEO data, and content. Uses E2B sandbox "
            "with ReAct loop (max 2 iterations) and model escalation."
        )

    @property
    def version(self) -> str:
        return "1.0.0"

    @property
    def timeout_seconds(self) -> float:
        return 300.0  # 5 minutes

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT

    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "anthropic", "model_name": "claude-sonnet-4-5-20250929"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "anthropic", "model_name": "claude-opus-4-6"},
        ]

    @property
    def agent_config(self) -> dict[str, Any]:
        return {
            "max_iterations": 2,
            "max_escalations": 1,
            "primary_model": "claude-sonnet-4-5-20250929",
            "escalation_model": "claude-opus-4-6",
            "sandbox_template": E2B_TEMPLATE,
            "tools_count": 13,
        }

    @property
    def graph_state_class(self) -> type:
        return FrontendAgentState

    # ------------------------------------------------------------------
    # Input Validation
    # ------------------------------------------------------------------

    async def validate_input(self, context: AgentContext) -> None:
        """
        Verify that required upstream agent outputs are present.

        The Frontend Agent REQUIRES:
        - intent_agent output (tech stack, capabilities)
        - design_agent output (blueprint)
        - seo_agent output
        - content_agent output
        """
        agent_outputs = context.get("agent_outputs", {})

        # Intent Agent — provides tech stack and capabilities
        intent_output = agent_outputs.get("intent_agent")
        if not intent_output:
            logger.warning(
                "Frontend Agent: 'intent_agent' output missing. "
                "Tech stack context will be unavailable."
            )

        # Design Agent is critical — contains the blueprint
        design_output = agent_outputs.get("design_agent")
        if not design_output:
            raise ValueError(
                "Frontend Agent requires 'design_agent' output (blueprint). "
                "Ensure the Design Agent ran successfully before Frontend Agent."
            )

        # SEO and Content are critical for a complete site
        seo_output = agent_outputs.get("seo_agent")
        if not seo_output:
            logger.warning(
                "Frontend Agent: 'seo_agent' output missing. "
                "SEO metadata will be incomplete."
            )

        content_output = agent_outputs.get("content_agent")
        if not content_output:
            logger.warning(
                "Frontend Agent: 'content_agent' output missing. "
                "Content may use fallback placeholders (violates spec)."
            )

    # ------------------------------------------------------------------
    # LangGraph Build
    # ------------------------------------------------------------------

    def build_graph(self, context: AgentContext) -> Any:
        """
        Build a compiled LangGraph with a single "build_frontend" node.

        The entire ReAct loop (scaffold → code → build → repair) runs
        inside that node.  We use LangGraph here for consistency with
        the orchestrator's execution model, but the internal iteration
        is managed by ReActExecutor (not by LangGraph edges).

        Args:
            context: AgentContext with session info, emitter, model_manager.

        Returns:
            Compiled LangGraph StateGraph.
        """
        workflow = StateGraph(FrontendAgentState)

        # Single node that runs the full frontend build
        workflow.add_node(
            "build_frontend",
            self.create_node_with_context(context, self._build_frontend_node),
        )

        workflow.set_entry_point("build_frontend")
        workflow.add_edge("build_frontend", END)

        return workflow.compile()

    # ------------------------------------------------------------------
    # The Build Node (runs inside LangGraph)
    # ------------------------------------------------------------------

    async def _build_frontend_node(
        self,
        state: FrontendAgentState,
        context: AgentContext,
    ) -> dict:
        """
        Core execution logic — runs the full frontend build lifecycle.

        This is invoked as a LangGraph node. It:
        1. Extracts upstream inputs
        2. Creates an E2B sandbox
        3. Builds LLM messages
        4. Runs the ReAct executor
        5. Runs guardrails
        6. Returns structured output

        Args:
            state: LangGraph state dict.
            context: AgentContext with session info, emitter, etc.

        Returns:
            Dict of output fields to merge into the graph state.
        """
        start_time = time.time()
        session_id = state.get("session_id", context.session_id)
        project_uid = state.get("project_uid", context.project_uid)
        agent_outputs = state.get("agent_outputs", context.get("agent_outputs", {}))

        # Create Redis handlers for dual-write (Stream + Pub/Sub → FE hydration)
        redis_publisher = None
        redis_stream = None
        try:
            from app.core.redis_client import redis_client as _redis_singleton
            from app.core.redis_handlers import PubSubHandler, StreamHandler

            await _redis_singleton.initialize()
            redis_publisher = PubSubHandler(_redis_singleton)
            redis_stream = StreamHandler(_redis_singleton)
        except Exception as exc:
            logger.warning(
                f"Redis unavailable — frontend events will not stream to FE client: {exc}"
            )

        # Create event emitter (dual-write: in-memory SSE + Redis pub/sub)
        events = FrontendEventEmitter(
            context.emitter,
            session_id,
            redis_publisher=redis_publisher,
            redis_stream=redis_stream,
            project_uid=project_uid,
        )

        # 1. Extract inputs from upstream agents
        intent_data = extract_intent_data(agent_outputs)
        blueprint = extract_blueprint(agent_outputs)
        seo_data = extract_seo_data(agent_outputs)
        content_data = extract_content_data(agent_outputs)

        # Determine project complexity for event
        file_tree = blueprint.get("file_tree", [])
        file_count = len(file_tree) if isinstance(file_tree, list) else 0
        business_type = blueprint.get("business_info", {}).get("type", "website")

        await events.frontend_started(
            business_type=business_type,
            complexity="complex" if file_count > 20 else "standard",
            file_count=file_count,
        )

        # 2. Create E2B sandbox
        sandbox = SandboxManager()
        try:
            await sandbox.create(template=E2B_TEMPLATE)
        except SandboxError as exc:
            error = create_frontend_error(
                FrontendErrorCode.FE_TOOL_ERROR,
                f"Failed to create sandbox: {exc}",
                recoverable=False,
            )
            await events.frontend_failed(error=str(exc), iterations_used=0)
            raise RuntimeError(error.message) from exc

        try:
            # 3. Build LLM messages
            messages = build_messages(
                intent_data=intent_data,
                blueprint=blueprint,
                seo_data=seo_data,
                content_data=content_data,
            )

            # 4. Create LLM caller function
            llm_caller = self._make_llm_caller(context)
            haiku_caller = self._make_haiku_caller(context)

            # 5. Run ReAct executor
            executor = ReActExecutor(
                sandbox=sandbox,
                llm_caller=llm_caller,
                event_emitter=events,
                haiku_caller=haiku_caller,
            )
            result: ExecutionResult = await executor.run(messages)

            # 6. Run guardrails (soft — logged, not blocking)
            guardrail_results = {}
            try:
                guardrail_results = await run_all_guardrails(
                    sandbox=sandbox,
                    blueprint=blueprint,
                    seo_data=seo_data,
                    content_data=content_data,
                    files_created=result.files_created,
                )
            except Exception as exc:
                logger.warning(f"Guardrails check failed (non-critical): {exc}")

            # 7. Build output dict (merged into LangGraph state)
            output: Dict[str, Any] = {
                "status": "success" if result.success else "failed",
                "build_success": result.build_success,
                "files_created": result.files_created,
                "files_modified": result.files_modified,
                "iterations_used": result.iterations_used,
                "escalated": result.escalated,
                "model_used": result.model_used,
                "total_tool_calls": result.total_tool_calls,
                "preview_url": result.preview_url or "",
                "screenshot_base64": result.screenshot_base64 or "",
                "token_usage": {
                    "input_tokens": result.total_input_tokens,
                    "output_tokens": result.total_output_tokens,
                },
                "guardrails": guardrail_results,
                "duration_ms": int((time.time() - start_time) * 1000),
            }

            # Include repair diagnostic if build failed
            if result.repair_diagnostic:
                output["repair_diagnostic"] = result.repair_diagnostic.model_dump()

            if result.error:
                output["error"] = result.error

            return output

        finally:
            # Always tear down sandbox
            await sandbox.destroy()

    # ------------------------------------------------------------------
    # LLM Caller Factory
    # ------------------------------------------------------------------

    def _make_llm_caller(self, context: AgentContext):
        """
        Create an async function that calls the LLM with tools.

        Uses the orchestrator's model_manager for the actual API call,
        wrapping it to match the Anthropic Messages API format expected
        by the ReAct executor.
        """

        async def call_llm(
            messages: List[Dict[str, Any]],
            tools: List[Dict[str, Any]],
            model: str = "claude-sonnet-4-5-20250929",
        ) -> Dict[str, Any]:
            """
            Call the Anthropic Claude API with messages and tools.

            Args:
                messages: Message array in Anthropic format.
                tools: Tool definitions in Anthropic format.
                model: Model identifier string.

            Returns:
                Response dict with content, stop_reason, usage.
            """
            try:
                # Extract system prompt from messages
                system_content = ""
                api_messages: List[Dict[str, Any]] = []
                for msg in messages:
                    if msg.get("role") == "system":
                        system_content = msg["content"]
                    else:
                        api_messages.append(msg)

                # Use the context's model_manager to make the API call
                mm = context.model_manager

                # Try to use the Anthropic client directly if available
                client = getattr(mm, "anthropic_client", None) or getattr(
                    mm, "_anthropic_client", None
                )
                if client:
                    response = await asyncio.to_thread(
                        client.messages.create,
                        model=model,
                        max_tokens=9000,
                        system=system_content,
                        messages=api_messages,
                        tools=tools,
                    )
                    return {
                        "content": [
                            _content_block_to_dict(b) for b in response.content
                        ],
                        "stop_reason": response.stop_reason,
                        "usage": {
                            "input_tokens": response.usage.input_tokens,
                            "output_tokens": response.usage.output_tokens,
                        },
                    }

                # Fallback: use model_manager's generate method (async to avoid blocking)
                prompt = _flatten_messages_to_prompt(system_content, api_messages)
                llm_type = self.preferred_llm["llm_type"]
                content, model_used, metadata = await self.acall_llm(
                    context, prompt, model=llm_type
                )

                return {
                    "content": [{"type": "text", "text": content}],
                    "stop_reason": "end_turn",
                    "usage": {
                        "input_tokens": (metadata or {}).get("input_tokens", 0),
                        "output_tokens": (metadata or {}).get("output_tokens", 0),
                    },
                }

            except Exception as exc:
                logger.error(f"Frontend Agent LLM call error: {exc}")
                raise

        return call_llm

    def _make_haiku_caller(self, context: AgentContext):
        """Create an async function for Haiku calls (context compression)."""

        async def call_haiku(prompt: str) -> str:
            try:
                content, _, _ = await self.acall_llm(
                    context, prompt, model=self.preferred_llm["llm_type"]
                )
                return content
            except Exception as exc:
                logger.warning(f"Haiku compression call failed: {exc}")
                return "Compression unavailable."

        return call_haiku

    # ------------------------------------------------------------------
    # Cancel Hook
    # ------------------------------------------------------------------

    async def on_cancel(self) -> None:
        """Clean up resources on cancellation."""
        logger.info("Frontend Agent: cancellation requested, cleaning up sandbox")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _content_block_to_dict(block: Any) -> Dict[str, Any]:
    """Convert an Anthropic content block to a dict."""
    if hasattr(block, "type"):
        if block.type == "text":
            return {"type": "text", "text": block.text}
        elif block.type == "tool_use":
            return {
                "type": "tool_use",
                "id": block.id,
                "name": block.name,
                "input": block.input,
            }
    return {"type": "text", "text": str(block)}


def _flatten_messages_to_prompt(system: str, messages: List[Dict]) -> str:
    """
    Flatten structured messages into a single prompt string.

    Used as a fallback when the Anthropic client is not directly available
    and we must go through the model_manager's simpler interface.
    """
    parts: List[str] = []
    if system:
        parts.append(f"System: {system}\n")
    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, list):
            text_parts = []
            for block in content:
                if isinstance(block, dict):
                    if block.get("type") == "text":
                        text_parts.append(block["text"])
                    elif block.get("type") == "tool_result":
                        text_parts.append(
                            f"[Tool Result: {block.get('content', '')}]"
                        )
                elif isinstance(block, str):
                    text_parts.append(block)
            content = "\n".join(text_parts)
        parts.append(f"{role.capitalize()}: {content}\n")
    return "\n".join(parts)
