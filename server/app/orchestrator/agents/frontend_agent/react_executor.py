"""
ReAct Executor — Shallow ReAct loop for the Frontend Agent.
Iteration 1 (Sonnet) → build check → optional escalation to Iteration 2 (Opus).
Max 2 iterations, context compression when tool history exceeds 72K tokens.
"""

from __future__ import annotations

import json
import logging
import re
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
MAX_TOOL_CALLS = 30  # Hard cap — optimized prompt targets 5 calls, but allow headroom for repairs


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

        # Pipelined execution: tools completed during LLM streaming
        self._pipelined_results: Dict[str, Dict[str, Any]] = {}  # tool_use_id → result
        
        # File path detection during streaming
        self._detected_file_paths: set = set()  # Track already emitted paths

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

        # Track iteration flow for summary
        iteration_flow = []
        
        # Continue calling the LLM until it stops requesting tools or we
        # detect a build check has been performed.
        # Iteration 1 (Sonnet): 6 calls max — forces efficient 3-turn pattern
        #   (turn1: configs+install, turn2: all files, turn3: build+fix)
        # Iteration 2 (Opus repair): 8 calls for error fixing
        max_llm_calls_per_iteration = 6 if iteration == 1 else 8
        llm_calls = 0
        tool_calls_this_iteration = 0

        while llm_calls < max_llm_calls_per_iteration:
            llm_calls += 1

            # Compress context if needed
            messages = await self._maybe_compress(messages)

            # Inject urgency hint when approaching the call limit
            remaining = max_llm_calls_per_iteration - llm_calls
            logger.info(f"LLM calls remaining for iteration {iteration}: {remaining}")
            if remaining <= 2 and not self._build_attempted and llm_calls > 2:
                # Add a system-level nudge to the last user message
                messages.append({
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"⚠️ IMPORTANT: You have {remaining + 1} LLM call(s) left. "
                                f"You MUST call `run_terminal` with `pnpm build` NOW. "
                                f"If any files are missing, they will cause build errors — "
                                f"write ALL remaining files first via write_files_batch, "
                                f"then call pnpm build in the SAME response."
                            ),
                        }
                    ],
                })

            # Call LLM with tools
            logger.info(f"Frontend Agent: LLM call #{llm_calls}/{max_llm_calls_per_iteration} with {len(messages)} messages and {len(tools)} tools")
            response = await self._call_llm(messages, tools)

            if response is None:
                logger.error("Frontend Agent: LLM returned None")
                break

            # ═══════════════════════════════════════════════════════════════
            # PRINT FULL LLM RESPONSE IN READABLE FORMAT
            # ═══════════════════════════════════════════════════════════════
            logger.info("")
            logger.info("┌─────────────────────────────────────────────────────────────────────")
            logger.info(f"│ 🤖 LLM RESPONSE #{llm_calls}")
            logger.info("├─────────────────────────────────────────────────────────────────────")
            logger.info(f"│ Stop Reason    : {response.get('stop_reason', 'N/A')}")
            logger.info(f"│ Model          : {response.get('model', self._current_model)}")
            usage = response.get("usage", {})
            logger.info(f"│ Input Tokens   : {usage.get('input_tokens', 0):,}")
            logger.info(f"│ Output Tokens  : {usage.get('output_tokens', 0):,}")
            logger.info("├─────────────────────────────────────────────────────────────────────")
            
            content_blocks = response.get("content", [])
            logger.info(f"│ Content Blocks : {len(content_blocks)}")
            
            for idx, block in enumerate(content_blocks, 1):
                block_type = block.get("type", "unknown") if isinstance(block, dict) else "text"
                logger.info(f"│")
                logger.info(f"│ [{idx}] Type: {block_type.upper()}")
                
                if isinstance(block, dict):
                    if block_type == "text":
                        text = block.get("text", "")
                        # Show first 1000 chars with line breaks preserved
                        preview = text[:1000] + ("..." if len(text) > 1000 else "")
                        for line in preview.split('\n')[:20]:  # Max 20 lines
                            logger.info(f"│     {line}")
                        if len(text) > 1000 or text.count('\n') > 20:
                            logger.info(f"│     ... ({len(text)} chars total)")
                    
                    elif block_type == "tool_use":
                        tool_name = block.get("name", "unknown")
                        tool_id = block.get("id", "")
                        tool_input = block.get("input", {})
                        logger.info(f"│     Tool Name : {tool_name}")
                        logger.info(f"│     Tool ID   : {tool_id}")
                        
                        # Pretty print tool input (with error handling)
                        try:
                            if tool_name == "write_files_batch":
                                files = tool_input.get("files", [])
                                logger.info(f"│     Files ({len(files)}):")
                                for f in files[:10]:
                                    if isinstance(f, dict):
                                        path = f.get("path", "?")
                                        content_len = len(f.get("content", ""))
                                        logger.info(f"│       • {path} ({content_len} chars)")
                                    else:
                                        logger.info(f"│       • {str(f)[:50]}")
                                if len(files) > 10:
                                    logger.info(f"│       • ... and {len(files) - 10} more files")
                            elif tool_name == "run_terminal":
                                logger.info(f"│     Command   : {tool_input.get('command', '')}")
                            elif tool_name == "apply_patch_set":
                                patches = tool_input.get("patches", [])
                                logger.info(f"│     Patches ({len(patches)}):")
                                for p in patches[:5]:
                                    if isinstance(p, dict):
                                        logger.info(f"│       • {p.get('path', '?')}")
                                    else:
                                        logger.info(f"│       • {str(p)[:50]}")
                            else:
                                # Generic: show first 500 chars of input
                                input_str = json.dumps(tool_input, indent=2, default=str)
                                for line in input_str[:500].split('\n')[:10]:
                                    logger.info(f"│     {line}")
                        except Exception as log_exc:
                            logger.info(f"│     [Error displaying tool input: {log_exc}]")
                            logger.info(f"│     Input keys: {list(tool_input.keys()) if isinstance(tool_input, dict) else 'N/A'}")
            
            logger.info("└─────────────────────────────────────────────────────────────────────")
            logger.info("")

            # Track tokens
            self._total_input_tokens += usage.get("input_tokens", 0)
            self._total_output_tokens += usage.get("output_tokens", 0)

            # Process the response
            stop_reason = response.get("stop_reason", "end_turn")
            
            # Track LLM call for summary
            llm_summary = {
                "call_num": llm_calls,
                "stop_reason": stop_reason,
                "input_tokens": usage.get('input_tokens', 0),
                "output_tokens": usage.get('output_tokens', 0),
                "text_outputs": [],
                "tool_calls": []
            }
            
            # Extract text and tool info for tracking
            for block in content_blocks:
                if isinstance(block, dict):
                    if block.get("type") == "text":
                        llm_summary["text_outputs"].append(block.get("text", "")[:200])
                    elif block.get("type") == "tool_use":
                        llm_summary["tool_calls"].append({
                            "tool": block.get("name", "unknown"),
                            "id": block.get("id", "")
                        })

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
            logger.info(f"LLM requested {len(tool_use_blocks)} tool call(s) in this response {tool_use_blocks}")

            # Count pipelined tools already executed during streaming
            pipelined_count = sum(
                1 for b in tool_use_blocks
                if b.get("id") in self._pipelined_results
            )
            if pipelined_count:
                logger.info(
                    f"Pipelined: {pipelined_count}/{len(tool_use_blocks)} tools "
                    f"already executed during LLM streaming"
                )

            # Execute each tool call (skip those already pipelined)
            tool_results = []
            tools_executed_this_call = []
            for tool_block in tool_use_blocks:
                tool_name = tool_block.get("name", "")
                tool_input = tool_block.get("input", {})
                tool_use_id = tool_block.get("id", "")

                self._tool_call_count += 1
                tool_calls_this_iteration += 1

                # Enforce tool call limit
                if self._tool_call_count > MAX_TOOL_CALLS:
                    raise RuntimeError(
                        f"Tool call limit exceeded ({MAX_TOOL_CALLS}). "
                        f"Stopping to prevent infinite loops."
                    )

                await self._events.tool_call(tool_name, tool_input)

                # Use pipelined result if available, otherwise execute now
                pipelined = self._pipelined_results.get(tool_use_id)
                if pipelined is not None:
                    result = pipelined["result"]
                    logger.info(
                        f"Using pipelined result for {tool_name} "
                        f"(tool_use_id={tool_use_id})"
                    )
                else:
                    result = await self._execute_tool_safe(tool_name, tool_input)
                
                # Track tool execution for summary
                tool_exec_summary = {
                    "tool": tool_name,
                    "status": result.get("status", "unknown"),
                }
                
                # Add specific result details based on tool
                if tool_name == "write_files_batch":
                    tool_exec_summary["files_count"] = result.get("count", 0)
                    tool_exec_summary["files"] = result.get("files_written", [])
                    # Emit final is_done event for file_creation stream
                    await self._events.file_creation("", is_done=True)
                elif tool_name == "run_terminal":
                    tool_exec_summary["command"] = tool_input.get("command", "")
                    tool_exec_summary["exit_code"] = result.get("exit_code", -1)
                elif tool_name == "create_file":
                    tool_exec_summary["file"] = tool_input.get("path", "")
                elif tool_name == "apply_patch_set":
                    tool_exec_summary["files_patched"] = result.get("count", 0)
                    
                tools_executed_this_call.append(tool_exec_summary)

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
            
            # ──────────────────────────────────────────────────────────
            # AUTO-INSTALL GUARD: If the LLM wrote package.json in its
            # first call but forgot to include `pnpm install`, run it
            # automatically instead of wasting an LLM call on it.
            # Detects monorepo structure and installs in all subdirectories.
            # ──────────────────────────────────────────────────────────
            # Check for any package.json (root or client/)
            has_package_json = any(
                f.endswith("package.json") for f in self._files_created
            )
            if llm_calls == 1 and has_package_json:
                has_install = any(
                    b.get("name") == "run_terminal"
                    and "install" in b.get("input", {}).get("command", "")
                    for b in tool_use_blocks
                )
                if not has_install:
                    logger.info("")
                    logger.info("┌─────────────────────────────────────────────────────────────────────")
                    logger.info("│ ⚡ AUTO-INSTALL TRIGGERED")
                    logger.info("├─────────────────────────────────────────────────────────────────────")
                    logger.info("│ Reason: LLM wrote package.json but didn't call pnpm install")
                    logger.info("│ Action: Detecting all package.json locations and installing...")
                    logger.info("└─────────────────────────────────────────────────────────────────────")
                    
                    # Find all package.json files that were created (monorepo detection)
                    package_json_dirs = set()
                    for file_path in self._files_created:
                        if file_path.endswith("package.json"):
                            # Extract directory (e.g., "client/package.json" → "client")
                            dir_path = file_path.rsplit("/", 1)[0] if "/" in file_path else "."
                            package_json_dirs.add(dir_path)
                    
                    # Sort to install root first, then subdirectories
                    install_dirs = sorted(package_json_dirs, key=lambda x: (x != ".", x))
                    
                    logger.info(f"│ Found {len(install_dirs)} package.json location(s):")
                    for d in install_dirs:
                        logger.info(f"│   • {d}/package.json")
                    logger.info("│")
                    
                    # Run pnpm install in each directory
                    install_results = []
                    for idx, dir_path in enumerate(install_dirs, 1):
                        if dir_path == ".":
                            cmd = "pnpm install"
                            display_dir = "root"
                        else:
                            cmd = f"cd {dir_path} && pnpm install"
                            display_dir = dir_path
                        
                        logger.info(f"│ [{idx}/{len(install_dirs)}] Installing in {display_dir}...")
                        install_start = time.time()
                        install_result = await self._execute_tool_safe(
                            "run_terminal", {"command": cmd}
                        )
                        install_duration = int((time.time() - install_start) * 1000)
                        
                        exit_code = install_result.get("exit_code", -1)
                        status = "✓" if exit_code == 0 else "✗"
                        logger.info(f"│     {status} Exit code {exit_code} ({install_duration}ms)")
                        
                        install_results.append({
                            "dir": display_dir,
                            "command": cmd,
                            "result": install_result,
                            "duration_ms": install_duration,
                        })
                    
                    # Log summary
                    logger.info("│")
                    logger.info("┌─────────────────────────────────────────────────────────────────────")
                    logger.info("│ ⚡ AUTO-INSTALL SUMMARY")
                    logger.info("├─────────────────────────────────────────────────────────────────────")
                    total_duration = sum(r["duration_ms"] for r in install_results)
                    failed = [r for r in install_results if r["result"].get("exit_code", -1) != 0]
                    
                    if not failed:
                        logger.info(f"│ Status      : ✓ ALL SUCCEEDED")
                    else:
                        logger.info(f"│ Status      : ✗ {len(failed)}/{len(install_results)} FAILED")
                        for r in failed:
                            logger.info(f"│   Failed in : {r['dir']}")
                            stderr = r["result"].get("stderr", "")[:300]
                            logger.info(f"│   Error     : {stderr}")
                    
                    logger.info(f"│ Total Time  : {total_duration}ms")
                    logger.info("└─────────────────────────────────────────────────────────────────────")
                    logger.info("")
                    
                    # Inject messages for each install command so LLM sees what happened
                    for r in install_results:
                        auto_tool_id = f"auto_pnpm_install_{r['dir'].replace('/', '_')}"
                        messages.append({
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "tool_use",
                                    "id": auto_tool_id,
                                    "name": "run_terminal",
                                    "input": {"command": r["command"]},
                                }
                            ],
                        })
                        messages.append({
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": auto_tool_id,
                                    "content": json.dumps(r["result"], default=str)[:8000],
                                }
                            ],
                        })
                        self._tool_call_count += 1
                        tool_calls_this_iteration += 1

            # Add tool execution results to tracking and append to iteration flow
            llm_summary["tools_executed"] = tools_executed_this_call
            iteration_flow.append(llm_summary)

        # ═══════════════════════════════════════════════════════════════
        # ALL LLM CALLS COMPLETED - PRINT COMPREHENSIVE SUMMARY
        # ═══════════════════════════════════════════════════════════════
        logger.info(
            f"━━━ Iteration {iteration} completed ━━━"
        )
        logger.info(
            f"    LLM calls: {llm_calls} | Tool calls: {tool_calls_this_iteration} | "
            f"Total tool calls: {self._tool_call_count}"
        )
        
        # Print complete iteration flow summary
        logger.info("")
        logger.info("╔═══════════════════════════════════════════════════════════════════════")
        logger.info(f"║ ITERATION {iteration} FLOW SUMMARY")
        logger.info("╠═══════════════════════════════════════════════════════════════════════")
        
        for step_idx, llm_call in enumerate(iteration_flow, 1):
            logger.info(f"║")
            logger.info(f"║ STEP {step_idx}: LLM Call #{llm_call['call_num']}")
            logger.info(f"║ ├─ Stop Reason: {llm_call['stop_reason']}")
            logger.info(f"║ ├─ Tokens: {llm_call['input_tokens']} in / {llm_call['output_tokens']} out")
            
            # Show text outputs
            if llm_call['text_outputs']:
                logger.info(f"║ ├─ LLM Said:")
                for text in llm_call['text_outputs']:
                    logger.info(f"║ │   → {text}")
            
            # Show tools executed with results
            if llm_call.get('tools_executed'):
                logger.info(f"║ └─ Tools Executed:")
                for idx, tool_exec in enumerate(llm_call['tools_executed'], 1):
                    logger.info(f"║     {idx}. {tool_exec['tool']} - {tool_exec['status']}")
                    
                    # Show specific details based on tool type
                    if tool_exec['tool'] == 'write_files_batch':
                        logger.info(f"║        ├─ Files: {tool_exec.get('files_count', 0)}")
                        files = tool_exec.get('files', [])
                        if files:
                            for file_path in files[:5]:  # Show first 5 files
                                logger.info(f"║        │  • {file_path}")
                            if len(files) > 5:
                                logger.info(f"║        │  • ... and {len(files) - 5} more")
                    
                    elif tool_exec['tool'] == 'run_terminal':
                        cmd = tool_exec.get('command', '')
                        exit_code = tool_exec.get('exit_code', -1)
                        logger.info(f"║        ├─ Command: {cmd}")
                        logger.info(f"║        └─ Exit Code: {exit_code}")
                    
                    elif tool_exec['tool'] == 'create_file':
                        logger.info(f"║        └─ File: {tool_exec.get('file', '')}")
                    
                    elif tool_exec['tool'] == 'apply_patch_set':
                        logger.info(f"║        └─ Files Patched: {tool_exec.get('files_patched', 0)}")
            else:
                logger.info(f"║ └─ No tools executed (iteration ended)")
        
        logger.info(f"║")
        logger.info(f"║ SUMMARY:")
        logger.info(f"║ ├─ Total LLM Calls: {llm_calls}")
        logger.info(f"║ ├─ Total Tool Executions: {tool_calls_this_iteration}")
        logger.info(f"║ ├─ Build Attempted: {self._build_attempted}")
        logger.info(f"║ ├─ Files Changed Since Build: {self._files_changed_since_build}")
        logger.info(f"║ └─ Files Created: {len(self._files_created)}")
        logger.info("╚═══════════════════════════════════════════════════════════════════════")
        logger.info("")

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
        """Call the LLM via injected llm_caller.

        Passes a `tool_ready_callback` so that completed tool_use blocks
        are executed *during* streaming — overlapping LLM generation with
        sandbox I/O (pipelined execution).
        """
        start_time = time.time()

        # Reset pipelined results for this call
        self._pipelined_results = {}
        
        # Reset file path detection for new LLM call
        self._detected_file_paths = set()

        try:
            response = await self._llm_caller(
                messages=messages,
                tools=tools,
                model=self._current_model,
                tool_ready_callback=self._on_tool_ready,
                text_stream_callback=self._on_file_detected,
            )
            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                f"LLM call completed in {duration_ms}ms (model: {self._current_model})"
            )
            return response
        except Exception as exc:
            duration_ms = int((time.time() - start_time) * 1000)
            logger.error(
                f"Frontend Agent LLM call failed after {duration_ms}ms: {exc}"
            )
            return None

    async def _on_tool_ready(self, tool_block: Dict[str, Any]) -> None:
        """Called by the LLM caller when a tool_use block finishes streaming.

        Only **file-write tools** are safe to pipeline (no ordering deps).
        Terminal commands, preview tools, and knowledge tools are deferred
        to the main ReAct loop for proper sequencing (e.g. ``pnpm install``
        must wait for ``package.json`` to be written).

        Results are stashed in ``self._pipelined_results`` keyed by
        ``tool_use_id`` and later picked up by the main loop (which
        skips re-execution for pipelined tools).
        """
        tool_name = tool_block.get("name", "")
        tool_input = tool_block.get("input", {})
        tool_use_id = tool_block.get("id", "")

        # Only pipeline file-write tools — everything else is deferred
        PIPELINEABLE_TOOLS = {
            "write_files_batch",
            "create_file",
            "apply_patch_set",
        }
        if tool_name not in PIPELINEABLE_TOOLS:
            logger.info(
                f"Pipelined: deferring {tool_name} to main loop "
                f"(tool_use_id={tool_use_id})"
            )
            return

        logger.info(
            f"Pipelined: executing {tool_name} during LLM streaming "
            f"(tool_use_id={tool_use_id})"
        )
        try:
            result = await self._execute_tool_safe(tool_name, tool_input)
            self._pipelined_results[tool_use_id] = {
                "result": result,
                "tool_name": tool_name,
                "tool_input": tool_input,
            }
        except Exception as exc:
            logger.error(
                f"Pipelined tool {tool_name} failed: {exc}"
            )
            self._pipelined_results[tool_use_id] = {
                "result": {
                    "status": "error",
                    "error": f"Pipelined execution failed: {exc}",
                },
                "tool_name": tool_name,
                "tool_input": tool_input,
            }
    
    async def _on_file_detected(self, text_buffer: str) -> None:
        """Called during LLM streaming to detect <savAction filePath="..."> tags in real-time."""
        # Parse XML-style tags from text stream (same as OLD streaming service)
        # Pattern: <savAction filePath="path/to/file.ext" />
        matches = re.finditer(r'<savAction\s+filePath="([^"]+)"\s*/>', text_buffer)
        
        for match in matches:
            file_path = match.group(1).strip()
            if file_path and file_path not in self._detected_file_paths:
                self._detected_file_paths.add(file_path)
                await self._events.file_creation(file_path, is_done=False)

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
            # Use `pnpm start` (production server) after a successful build —
            # it skips compilation and starts in ~2s vs ~10s for `pnpm dev`.
            dev_info = await self._sandbox.start_dev_server(
                command="pnpm start", port=3000
            )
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
