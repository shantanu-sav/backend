"""
ReAct Executor — Shallow ReAct loop for the Frontend Agent.
Iteration 1 (Sonnet) → build check → optional escalation to Iteration 2 (Opus).
Max 2 iterations, context compression when tool history exceeds 72K tokens.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple

from .errors import (
    build_repair_diagnostic,
    RepairDiagnostic,
)

from .events import FrontendEventEmitter
from .prompts import (
    build_iteration2_context,
    compress_tool_history,
)
from .tools import execute_tool, get_all_tool_schemas

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_ITERATIONS = 2
MAX_ESCALATIONS = 1

# Model identifiers
MODEL_SONNET = "claude-sonnet-4-5-20250929"
MODEL_OPUS = "claude-opus-4-6"

# Token budget thresholds
MAX_CONTEXT_TOKENS_ESTIMATE = 72000  # Trigger compression above this
TOKENS_PER_CHAR_ESTIMATE = 0.25  # Rough char→token ratio

# Safety limits
MAX_TOOL_CALLS = 120  # Hard cap to prevent infinite loops


# ---------------------------------------------------------------------------
# Execution Result
# ---------------------------------------------------------------------------

class ExecutionResult:
    """Result from the ReAct executor."""

    def __init__(self) -> None:
        self.success: bool = False
        self.files_created: List[str] = []
        self.files_modified: List[str] = []
        self.build_output: str = ""
        self.build_success: bool = False
        self.iterations_used: int = 0
        self.escalated: bool = False
        self.model_used: str = MODEL_SONNET
        self.attempted_fixes: List[str] = []
        self.total_tool_calls: int = 0
        self.total_input_tokens: int = 0
        self.total_output_tokens: int = 0
        self.preview_url: Optional[str] = None
        self.screenshot_base64: Optional[str] = None
        self.repair_diagnostic: Optional[RepairDiagnostic] = None
        self.error: Optional[str] = None
        self.duration_ms: int = 0


# ---------------------------------------------------------------------------
# ReAct Executor
# ---------------------------------------------------------------------------

class ReActExecutor:
    """Executes the Frontend Agent's Shallow ReAct loop."""

    def __init__(
        self,
        sandbox,
        llm_caller: Callable[..., Coroutine],
        event_emitter: FrontendEventEmitter,
        haiku_caller: Optional[Callable[..., Coroutine]] = None,
    ) -> None:
        self._sandbox = sandbox
        self._llm_caller = llm_caller
        self._events = event_emitter
        self._haiku_caller = haiku_caller

        # State tracking
        self._current_model = MODEL_SONNET
        self._escalation_count = 0
        self._iteration = 0
        self._tool_call_count = 0
        self._files_created: List[str] = []
        self._files_modified: List[str] = []
        self._attempted_fixes: List[str] = []
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._build_attempted = False
        self._last_build_output: str = ""
        self._files_changed_since_build = False

    async def run(self, initial_messages: List[Dict[str, Any]]) -> ExecutionResult:
        """Execute the full ReAct loop and return ExecutionResult."""
        start_time = time.time()
        result = ExecutionResult()
        messages = list(initial_messages)
        tools = get_all_tool_schemas()

        try:
            for iteration in range(1, MAX_ITERATIONS + 1):
                self._iteration = iteration
                logger.info(
                    f"Frontend Agent: iteration {iteration}/{MAX_ITERATIONS} "
                    f"(model: {self._current_model})"
                )

                # Run the think → act → observe loop for this iteration
                build_success, build_output = await self._run_iteration(
                    messages, tools, iteration
                )
                logger.info(f"build_success={build_success}, build_output={build_output}")

                result.iterations_used = iteration

                if build_success:
                    # Build passed — collect output and return
                    result.success = True
                    result.build_success = True
                    result.build_output = build_output

                    # Optionally capture preview (commented out for speed)
                    await self._try_capture_preview(result)

                    await self._events.frontend_complete(
                        files_created=self._files_created,
                        build_success=True,
                        duration_ms=int((time.time() - start_time) * 1000),
                    )
                    break

                # Build failed
                result.build_output = build_output

                if iteration < MAX_ITERATIONS:
                    # Escalate model for next iteration
                    if self._escalation_count < MAX_ESCALATIONS:
                        self._escalation_count += 1
                        old_model = self._current_model
                        self._current_model = MODEL_OPUS
                        await self._events.model_escalated(old_model, MODEL_OPUS)
                        logger.info(
                            f"Frontend Agent: escalating model {old_model} → {MODEL_OPUS}"
                        )

                    # Build iteration 2 context with error info
                    messages = build_iteration2_context(
                        build_errors=build_output,
                        files_created=self._files_created,
                        attempted_fixes=self._attempted_fixes,
                        previous_messages=messages,
                    )
                else:
                    # Exhausted all iterations — hand to Repair Agent
                    result.success = False
                    result.build_success = False
                    result.error = f"Build failed after {iteration} iterations"
                    result.repair_diagnostic = build_repair_diagnostic(
                        iterations_used=iteration,
                        escalated=self._escalation_count > 0,
                        build_error_output=build_output,
                        files_created=self._files_created,
                        attempted_fixes=self._attempted_fixes,
                        time_remaining_ms=0,
                    )
                    await self._events.frontend_failed(
                        error=result.error,
                        iterations_used=iteration,
                    )

        except Exception as exc:
            logger.exception(f"Frontend Agent ReAct executor error: {exc}")
            result.success = False
            result.error = f"Executor error: {type(exc).__name__}: {exc}"
            await self._events.frontend_failed(
                error=result.error,
                iterations_used=self._iteration,
            )

        # Finalize result
        result.files_created = list(set(self._files_created))
        result.files_modified = list(set(self._files_modified))
        result.escalated = self._escalation_count > 0
        result.model_used = self._current_model
        result.attempted_fixes = self._attempted_fixes
        result.total_tool_calls = self._tool_call_count
        result.total_input_tokens = self._total_input_tokens
        result.total_output_tokens = self._total_output_tokens
        result.preview_url = self._sandbox.preview_url
        result.duration_ms = int((time.time() - start_time) * 1000)

        return result

    # ------------------------------------------------------------------
    # Single Iteration
    # ------------------------------------------------------------------

    async def _run_iteration(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        iteration: int,
    ) -> Tuple[bool, str]:
        """Run one iteration: think → act → build check. Returns (success, output)."""
        self._build_attempted = False
        self._last_build_output = ""
        self._files_changed_since_build = False

        # Continue calling the LLM until it stops requesting tools or we
        # detect a build check has been performed
        max_llm_calls_per_iteration = 40  # Safety limit
        llm_calls = 0

        while llm_calls < max_llm_calls_per_iteration:
            llm_calls += 1

            # Compress context if needed
            messages = await self._maybe_compress(messages)

            # Call LLM with tools
            response = await self._call_llm(messages, tools)

            if response is None:
                logger.error("Frontend Agent: LLM returned None")
                break

            # Track tokens
            usage = response.get("usage", {})
            self._total_input_tokens += usage.get("input_tokens", 0)
            self._total_output_tokens += usage.get("output_tokens", 0)

            # Process the response
            stop_reason = response.get("stop_reason", "end_turn")
            content_blocks = response.get("content", [])

            # NOTE: SAV tag events (thought/reasoning/suggestions) are emitted
            # progressively during streaming inside the LLM caller — no post-
            # processing needed here.

            # Add assistant response to messages
            messages.append({"role": "assistant", "content": content_blocks})

            # Check for tool use
            tool_use_blocks = [
                b for b in content_blocks
                if isinstance(b, dict) and b.get("type") == "tool_use"
            ]

            if not tool_use_blocks:
                # No more tool calls — agent is done for this iteration
                break

            # Execute each tool call
            tool_results = []
            for tool_block in tool_use_blocks:
                tool_name = tool_block.get("name", "")
                tool_input = tool_block.get("input", {})
                tool_use_id = tool_block.get("id", "")

                self._tool_call_count += 1

                # Enforce tool call limit
                if self._tool_call_count > MAX_TOOL_CALLS:
                    raise RuntimeError(
                        f"Tool call limit exceeded ({MAX_TOOL_CALLS}). "
                        f"Stopping to prevent infinite loops."
                    )

                await self._events.tool_call(tool_name, tool_input)

                # Execute the tool
                result = await self._execute_tool_safe(tool_name, tool_input)

                # Track file operations (supports single + batch tools)
                self._track_file_operations(tool_name, tool_input, result)

                # Check if this was a build command
                if tool_name == "run_terminal" and self._is_build_command(
                    tool_input.get("command", "")
                ):
                    self._build_attempted = True
                    self._files_changed_since_build = False  # Reset — we just built
                    build_output = result.get("stdout", "") + "\n" + result.get("stderr", "")
                    build_success = result.get("exit_code", -1) == 0

                    await self._events.build_result(
                        success=build_success,
                        error_summary=result.get("stderr", "")[:500] if not build_success else None,
                        duration_ms=0,
                    )

                    if build_success:
                        # Build passed — return immediately
                        return True, build_output.strip()

                    # Build failed — save output for iteration 2 handoff
                    self._last_build_output = build_output.strip()

                    # Let the LLM see the error and try to fix
                    # (inline repair, still same iteration)
                    fix_desc = f"Iteration {iteration}: build failed, attempting inline repair"
                    self._attempted_fixes.append(fix_desc)
                    await self._events.repair_attempt(
                        file="(build output)",
                        error_type="build_error",
                    )

                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_use_id,
                    "content": json.dumps(result, default=str)[:8000],
                })

            # Add tool results to messages
            messages.append({"role": "user", "content": tool_results})

        # Force a (re)build if:
        # 1. No build was attempted at all, OR
        # 2. Build failed and the LLM modified files afterwards (inline repair)
        #    but didn't run another build explicitly
        needs_build = (
            not self._build_attempted
            or (self._build_attempted and self._files_changed_since_build)
        )

        if needs_build:
            logger.info(
                f"Frontend Agent: forcing final build "
                f"(attempted={self._build_attempted}, "
                f"files_changed_since={self._files_changed_since_build})"
            )
            await self._events.build_started()
            build_result = await self._execute_tool_safe(
                "run_terminal", {"command": "pnpm build"}
            )
            build_output = (
                build_result.get("stdout", "") + "\n" + build_result.get("stderr", "")
            )
            build_success = build_result.get("exit_code", -1) == 0

            self._last_build_output = build_output.strip()

            await self._events.build_result(
                success=build_success,
                error_summary=build_result.get("stderr", "")[:500] if not build_success else None,
            )
            return build_success, build_output.strip()

        # Build was attempted, failed, and LLM made no further changes
        return False, self._last_build_output or "Build failed (no output captured)"

    # ------------------------------------------------------------------
    # LLM Calling
    # ------------------------------------------------------------------

    async def _call_llm(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Call the LLM via injected llm_caller."""
        try:
            response = await self._llm_caller(
                messages=messages,
                tools=tools,
                model=self._current_model,
            )
            return response
        except Exception as exc:
            logger.error(f"Frontend Agent LLM call failed: {exc}")
            return None

    # ------------------------------------------------------------------
    # Tool Execution
    # ------------------------------------------------------------------

    async def _execute_tool_safe(
        self, tool_name: str, tool_input: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Execute a tool with error handling."""
        try:
            result = await execute_tool(tool_name, tool_input, self._sandbox)
            return result
        except Exception as exc:
            logger.error(f"Tool '{tool_name}' execution failed: {exc}")
            return {
                "status": "error",
                "error": f"Tool execution failed: {type(exc).__name__}: {exc}",
            }

    def _track_file_operations(
        self, tool_name: str, tool_input: Dict[str, Any], result: Dict[str, Any]
    ) -> None:
        """Track which files were created or modified (supports batch tools)."""
        if result.get("status") == "error":
            return

        # Batch tools: write_files_batch, apply_patch_set
        for path in result.get("files_written", []):
            if path not in self._files_created:
                self._files_created.append(path)
            self._files_changed_since_build = True

        for path in result.get("files_patched", []):
            if path not in self._files_modified:
                self._files_modified.append(path)
            self._files_changed_since_build = True

        # Single-file tools: create_file, edit_file, delete_file
        path = tool_input.get("path", "")
        if not path:
            return

        if tool_name == "create_file":
            if path not in self._files_created:
                self._files_created.append(path)
            self._files_changed_since_build = True
        elif tool_name == "edit_file":
            if path not in self._files_modified:
                self._files_modified.append(path)
            self._files_changed_since_build = True
        elif tool_name == "delete_file":
            if path in self._files_created:
                self._files_created.remove(path)
            self._files_changed_since_build = True

    # ------------------------------------------------------------------
    # Build Detection
    # ------------------------------------------------------------------

    @staticmethod
    def _is_build_command(command: str) -> bool:
        """Check if a command is a build command."""
        build_patterns = [
            "pnpm build",
            "pnpm run build",
            "npm run build",
            "next build",
        ]
        return any(p in command for p in build_patterns)

    # ------------------------------------------------------------------
    # Context Compression
    # ------------------------------------------------------------------

    async def _maybe_compress(
        self, messages: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Compress tool history if context exceeds ~72K tokens."""
        # Estimate total tokens from message lengths
        total_chars = sum(
            len(json.dumps(m, default=str)) for m in messages
        )
        estimated_tokens = int(total_chars * TOKENS_PER_CHAR_ESTIMATE)

        if estimated_tokens > MAX_CONTEXT_TOKENS_ESTIMATE and self._haiku_caller:
            logger.info(
                f"Frontend Agent: context ~{estimated_tokens} tokens, "
                f"compressing tool history"
            )
            return await compress_tool_history(
                messages, self._haiku_caller, max_recent=10
            )

        return messages

    # ------------------------------------------------------------------
    # Preview Capture
    # ------------------------------------------------------------------

    async def _try_capture_preview(self, result: ExecutionResult) -> None:
        """Optionally start dev server and capture screenshot after build success."""
        try:
            # Start dev server
            dev_info = await self._sandbox.start_dev_server()
            url = dev_info.get("url")
            if url:
                result.preview_url = url
                await self._events.preview_ready(url)

                # Try to capture screenshot
                # screenshot = await self._sandbox.screenshot(url=url)
                # if screenshot:
                #     result.screenshot_base64 = screenshot
                #     await self._events.screenshot_captured(screenshot)
        except Exception as exc:
            logger.warning(f"Preview capture failed (non-critical): {exc}")
