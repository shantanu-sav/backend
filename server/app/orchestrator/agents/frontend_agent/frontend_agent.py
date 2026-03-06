"""
Frontend Agent — The Builder
=============================

Agent #5 in the Savannah Multi-Agent Pipeline.

Subclasses the orchestrator's BaseAgent and implements execute() to:
1. Parse upstream inputs (intent, blueprint, SEO, content)
2. Create an E2B sandbox
3. Run the ReAct executor (think → act → build check, max 2 iterations)
4. Collect output (files, build status, preview, diagnostics)
5. Tear down sandbox and return results

Model: Anthropic Claude Sonnet 4.5 (primary), Opus 4.5 (escalation on failure)
Timeout: 900 seconds (15 minutes)
Max Iterations: 2

The tool-calling loop is managed by our own ReActExecutor.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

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


class FrontendAgent(BaseAgent):
    """
    The Builder — translates the architect's vision into production Next.js code.

    Receives the full design blueprint, SEO data, content, and database schema
    from upstream agents. Produces a complete, building Next.js 14 App Router
    project inside an E2B sandbox.

    Execution flow (inside execute()):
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
        return 900.0  # 15 minutes — Claude tool-calling loop + pnpm install/build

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
        logger.info(f"agent_outputs : {agent_outputs}")

        # Intent Agent — provides tech stack and capabilities
        intent_output = agent_outputs.get("intent_agent")
        if not intent_output:
            logger.info(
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
            logger.info(
                "Frontend Agent: 'seo_agent' output missing. "
                "SEO metadata will be incomplete."
            )

        content_output = agent_outputs.get("content_agent")
        if not content_output:
            logger.info(
                "Frontend Agent: 'content_agent' output missing. "
                "Content may use fallback placeholders (violates spec)."
            )

    # ------------------------------------------------------------------
    # Core Execution
    # ------------------------------------------------------------------

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Execute the frontend build lifecycle.

        1. Extracts upstream inputs
        2. Creates an E2B sandbox
        3. Builds LLM messages
        4. Runs the ReAct executor
        5. Runs guardrails
        6. Returns structured output

        Args:
            context: AgentContext with session info, emitter, etc.

        Returns:
            Dict containing build results.
        """
        start_time = time.time()
        session_id = context.session_id
        project_uid = context.project_uid
        agent_outputs = context.get("agent_outputs", {})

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
        logger.info(f"intnet data : {intent_data}")
        logger.info(f"blueprint data : {blueprint}")
        logger.info(f"seo data : {seo_data}")
        logger.info(f"content data : {content_data}")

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

            # 4. Create LLM caller function (streaming — emits thought/reasoning/suggestions events)
            llm_caller = self._make_llm_caller(context, events)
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

            # 7. Build output dict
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
            # TODO: Re-enable after testing
            # Always tear down sandbox
            # await sandbox.destroy()
            logger.info(f"Skipping sandbox.destroy() for testing — sandbox_id={sandbox.sandbox_id}")

    # ------------------------------------------------------------------
    # LLM Caller Factory
    # ------------------------------------------------------------------

    def _make_llm_caller(self, context: AgentContext, event_emitter=None):
        """
        Create an async function that calls the LLM with streaming.

        Uses the Anthropic Python SDK with streaming to emit
        thought/reasoning/suggestions events progressively as text
        deltas arrive — matching the fullstack StreamingContentParser flow.
        Tool-use blocks are accumulated and returned in the final dict.
        """
        import re

        # Lightweight SAV tag patterns (same tags as StreamingContentParser)
        _re_thought_start = re.compile(r'<savthought>', re.IGNORECASE)
        _re_thought_end = re.compile(r'</savthought>', re.IGNORECASE)
        _re_reasoning_start = re.compile(r'<savreasoning>', re.IGNORECASE)
        _re_reasoning_end = re.compile(r'</savreasoning>', re.IGNORECASE)
        _re_suggestions_start = re.compile(r'<savsuggestions>', re.IGNORECASE)
        _re_suggestions_end = re.compile(r'</savsuggestions>', re.IGNORECASE)

        async def call_llm(
            messages: List[Dict[str, Any]],
            tools: List[Dict[str, Any]],
            model: str = "claude-sonnet-4-5-20250929",
        ) -> Dict[str, Any]:
            """
            Stream the Anthropic Claude API, emitting SAV events in real-time.

            Text deltas are scanned for <savthought>/<savreasoning>/<savsuggestions>
            tags. As soon as content inside a tag is detected, it is emitted via
            the FrontendEventEmitter (dual Redis + SSE) — giving the frontend
            the same progressive thought/reasoning/suggestions as the fullstack
            streaming parser.

            Returns the complete response dict (same shape as before).
            """
            try:
                import anthropic
                from app.core.config import settings

                # Extract system prompt from messages
                system_content = ""
                api_messages: List[Dict[str, Any]] = []
                for msg in messages:
                    if msg.get("role") == "system":
                        system_content = msg["content"]
                    else:
                        api_messages.append(msg)

                client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

                # --- Stream the response (async) ---
                content_blocks: List[Dict[str, Any]] = []
                current_text_buffer = ""  # Buffer for the current text block
                current_tool_input_json = ""  # Buffer for tool input JSON deltas
                current_tool_block: Optional[Dict[str, Any]] = None
                input_tokens = 0
                output_tokens = 0
                stop_reason = "end_turn"

                # SAV tag streaming state
                sav_last_emitted_thought = ""
                sav_last_emitted_reasoning = ""
                sav_last_emitted_suggestions = ""

                async with client.messages.stream(
                    model=model,
                    max_tokens=16000,
                    system=system_content,
                    messages=api_messages,
                    tools=tools,
                ) as stream:
                    async for event in stream:
                        # --- Handle different stream event types ---

                        if event.type == "content_block_start":
                            block = event.content_block
                            if block.type == "text":
                                current_text_buffer = ""
                            elif block.type == "tool_use":
                                current_tool_block = {
                                    "type": "tool_use",
                                    "id": block.id,
                                    "name": block.name,
                                    "input": {},
                                }
                                current_tool_input_json = ""

                        elif event.type == "content_block_delta":
                            delta = event.delta
                            if delta.type == "text_delta":
                                current_text_buffer += delta.text

                                # --- Progressive SAV tag parsing ---
                                if event_emitter:
                                    await self._emit_sav_deltas(
                                        current_text_buffer,
                                        event_emitter,
                                        _re_thought_start, _re_thought_end,
                                        _re_reasoning_start, _re_reasoning_end,
                                        _re_suggestions_start, _re_suggestions_end,
                                        sav_last_emitted_thought,
                                        sav_last_emitted_reasoning,
                                        sav_last_emitted_suggestions,
                                    )
                                    # Update tracking (need mutable state)
                                    sav_last_emitted_thought = self._extract_sav_content(
                                        current_text_buffer, _re_thought_start, _re_thought_end
                                    ) or sav_last_emitted_thought
                                    sav_last_emitted_reasoning = self._extract_sav_content(
                                        current_text_buffer, _re_reasoning_start, _re_reasoning_end
                                    ) or sav_last_emitted_reasoning
                                    sav_last_emitted_suggestions = self._extract_sav_content(
                                        current_text_buffer, _re_suggestions_start, _re_suggestions_end
                                    ) or sav_last_emitted_suggestions

                            elif delta.type == "input_json_delta":
                                current_tool_input_json += delta.partial_json

                        elif event.type == "content_block_stop":
                            if current_text_buffer:
                                content_blocks.append({
                                    "type": "text",
                                    "text": current_text_buffer,
                                })
                                current_text_buffer = ""
                            elif current_tool_block is not None:
                                # Parse accumulated JSON for tool input
                                try:
                                    import json as _json
                                    current_tool_block["input"] = _json.loads(
                                        current_tool_input_json
                                    ) if current_tool_input_json else {}
                                except Exception:
                                    current_tool_block["input"] = {}
                                content_blocks.append(current_tool_block)
                                current_tool_block = None
                                current_tool_input_json = ""

                        elif event.type == "message_delta":
                            stop_reason = getattr(event.delta, "stop_reason", "end_turn") or "end_turn"

                        elif event.type == "message_start":
                            usage = getattr(event.message, "usage", None)
                            if usage:
                                input_tokens = getattr(usage, "input_tokens", 0)

                    # Get final usage from the stream
                    final_message = await stream.get_final_message()
                    if final_message and final_message.usage:
                        input_tokens = final_message.usage.input_tokens
                        output_tokens = final_message.usage.output_tokens

                # Log full SAV tag content for debugging
                full_text = " ".join(
                    b["text"] for b in content_blocks if b.get("type") == "text"
                )
                final_thought = self._extract_sav_content(
                    full_text, _re_thought_start, _re_thought_end
                )
                final_reasoning = self._extract_sav_content(
                    full_text, _re_reasoning_start, _re_reasoning_end
                )
                final_suggestions = self._extract_sav_content(
                    full_text, _re_suggestions_start, _re_suggestions_end
                )
                if final_thought:
                    logger.info(f"[SAV THOUGHT]\n{final_thought}")
                if final_reasoning:
                    logger.info(f"[SAV REASONING]\n{final_reasoning}")
                if final_suggestions:
                    logger.info(f"[SAV SUGGESTIONS]\n{final_suggestions}")

                return {
                    "content": content_blocks,
                    "stop_reason": stop_reason,
                    "usage": {
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                    },
                }

            except Exception as exc:
                logger.error(f"Frontend Agent LLM streaming error: {exc}")
                raise

        return call_llm

    @staticmethod
    def _extract_sav_content(buffer: str, start_re, end_re) -> str:
        """Extract content between SAV opening and closing tags."""
        start_m = start_re.search(buffer)
        if not start_m:
            return ""
        after = buffer[start_m.end():]
        end_m = end_re.search(after)
        if end_m:
            return after[:end_m.start()].strip()
        return after.strip()

    @staticmethod
    async def _emit_sav_deltas(
        buffer: str,
        emitter,
        thought_start, thought_end,
        reasoning_start, reasoning_end,
        suggestions_start, suggestions_end,
        last_thought: str,
        last_reasoning: str,
        last_suggestions: str,
    ) -> None:
        """
        Emit incremental thought/reasoning/suggestions events
        as text deltas arrive from the streaming LLM response.

        Uses the same event names as StreamingContentParser so the
        frontend client gets identical event shapes.
        """

        # --- THOUGHT ---
        if thought_start.search(buffer):
            start_m = thought_start.search(buffer)
            after = buffer[start_m.end():]
            end_m = thought_end.search(after)
            content = after[:end_m.start()].strip() if end_m else after.strip()
            if content and content != last_thought:
                new_delta = content[len(last_thought):]
                if new_delta.strip():
                    is_done = end_m is not None
                    await emitter.thought(new_delta, is_done=is_done)

        # --- REASONING ---
        if reasoning_start.search(buffer):
            start_m = reasoning_start.search(buffer)
            after = buffer[start_m.end():]
            end_m = reasoning_end.search(after)
            content = after[:end_m.start()].strip() if end_m else after.strip()
            if content and content != last_reasoning:
                new_delta = content[len(last_reasoning):]
                if new_delta.strip():
                    is_done = end_m is not None
                    await emitter.reasoning(new_delta, is_done=is_done)

        # --- SUGGESTIONS ---
        if suggestions_start.search(buffer):
            start_m = suggestions_start.search(buffer)
            after = buffer[start_m.end():]
            end_m = suggestions_end.search(after)
            content = after[:end_m.start()].strip() if end_m else after.strip()
            if content and content != last_suggestions:
                new_delta = content[len(last_suggestions):]
                if new_delta.strip():
                    is_done = end_m is not None
                    await emitter.suggestions(new_delta, is_done=is_done)

    def _make_haiku_caller(self, context: AgentContext):
        """Create an async function for Haiku calls (context compression)."""

        async def call_haiku(prompt: str) -> str:
            try:
                import anthropic
                from app.core.config import settings

                client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
                response = await client.messages.create(
                    model="claude-haiku-3-5-20241022",
                    max_tokens=4096,
                    messages=[{"role": "user", "content": prompt}],
                )
                return response.content[0].text if response.content else ""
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
