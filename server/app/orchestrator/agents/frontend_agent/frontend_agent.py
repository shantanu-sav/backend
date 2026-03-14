"""
Frontend Agent — Agent #5 in the Savannah Multi-Agent Pipeline.
Subclasses BaseAgent. Creates an E2B sandbox → runs ReAct executor
(max 2 iterations, model escalation) → collects output.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import anthropic

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ....core.constants import STATIC_FILES_PATH
from deployment.code_utils import copy_template_files, get_template_files_for_sandbox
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
        return 900.0  # 5 minutes — aggressive budget for fast builds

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
            "tools_count": 15,
        }

    # ------------------------------------------------------------------
    # Input Validation
    # ------------------------------------------------------------------

    async def validate_input(self, context: AgentContext) -> None:
        """
        Verify that required upstream agent outputs are present.

        The Frontend Agent REQUIRES:
        - intent_agent output (tech stack, capabilities)
        - architecture_agent output (blueprint)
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

        # Architecture Agent is critical — contains the blueprint
        architecture_output = agent_outputs.get("architecture")
        if not architecture_output:
            raise ValueError(
                "Frontend Agent requires 'architecture' output (blueprint). "
                "Ensure the Architecture Agent ran successfully before Frontend Agent."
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
        logger.info(f"Frontend Agent started — session_id={session_id}, project_uid={project_uid}")
        # Event emitter — delegates to the orchestrator's SSEEmitter
        # which already handles Redis Stream + Pub/Sub dual-write.
        events = FrontendEventEmitter(context.emitter, session_id)

        # 1. Extract inputs from upstream agents
        intent_data = extract_intent_data(agent_outputs)
        blueprint = extract_blueprint(agent_outputs)
        seo_data = extract_seo_data(agent_outputs)
        content_data = extract_content_data(agent_outputs)
        logger.info(f"intent data : {intent_data}")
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
            sandbox_start = time.time()
            await sandbox.create(template=E2B_TEMPLATE)
            sandbox_creation_ms = int((time.time() - sandbox_start) * 1000)
            logger.info(f"E2B sandbox created in {sandbox_creation_ms}ms")
            
            # Copy template files to sandbox BEFORE build (inspector.js, savBadge.js, sav_favicon.svg)
            try:
                template_files = get_template_files_for_sandbox()
                logger.info(f"📋 Preparing to copy {len(template_files)} template files to sandbox...")
                
                for dest_path, content in template_files:
                    await sandbox.write_file(dest_path, content)
                    logger.info(f"  ✓ Copied {dest_path} ({len(content)} bytes)")
                
                logger.info(f"✅ Successfully copied {len(template_files)} template files to sandbox")
            except Exception as template_exc:
                logger.error(f"❌ Failed to copy template files to sandbox: {template_exc}", exc_info=True)
                # Continue anyway - template files are nice-to-have, not critical for build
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
            logger.info(f"llm_caller : {llm_caller}")
            haiku_caller = self._make_haiku_caller(context)
            logger.info(f"haiku_caller : {haiku_caller}")

            # 5. Run ReAct executor
            executor = ReActExecutor(
                sandbox=sandbox,
                llm_caller=llm_caller,
                event_emitter=events,
                haiku_caller=haiku_caller,
            )
            result: ExecutionResult = await executor.run(messages)

            # Log all files created in sandbox (tracked by executor)
            logger.info("📂 Files created in E2B sandbox:")
            logger.info(f"📊 SANDBOX FILE INVENTORY: {len(result.files_created)} files tracked")
            logger.info("=" * 80)
            
            # Group files by directory for better readability
            public_files = [f for f in result.files_created if "/public/" in f or f.startswith("public/")]
            src_files = [f for f in result.files_created if "/src/" in f or f.startswith("src/")]
            config_files = [f for f in result.files_created if f.endswith(('.json', '.js', '.ts', '.config.js', '.config.ts'))]
            
            logger.info(f"📁 Public folder: {len(public_files)} files")
            for f in public_files:
                logger.info(f"  ✓ {f}")
            
            logger.info(f"📁 Src folder: {len(src_files)} files (showing first 10)")
            for f in src_files[:10]:
                logger.info(f"  ✓ {f}")
            if len(src_files) > 10:
                logger.info(f"  ... and {len(src_files) - 10} more")
            
            logger.info(f"📁 Config files: {len(config_files)} files")
            for f in config_files:
                logger.info(f"  ✓ {f}")
                
            logger.info("=" * 80)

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

            # 7. Save files to static folder for testing/inspection
            saved_files_info = None
            try:
                saved_files_info = await self._save_files_to_static(
                    sandbox=sandbox,
                    project_uid=project_uid,
                    files_created=result.files_created,
                )
                logger.info(f"💾 Saved {saved_files_info['saved_count']} files to static/{project_uid}")
                
                # Copy template files to static folder for persistence
                base_dir = Path(STATIC_FILES_PATH) / project_uid
                copy_template_files(base_dir)
                logger.info(f"📋 Copied template files to static/{project_uid}/client/public")
            except Exception as exc:
                logger.warning(f"Failed to save files to static folder (non-critical): {exc}")

            # 8. Build output dict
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
            
            # Include saved files info if available
            if saved_files_info:
                output["static_files"] = saved_files_info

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
    # File Persistence Helper
    # ------------------------------------------------------------------

    async def _save_files_to_static(
        self,
        sandbox: SandboxManager,
        project_uid: str,
        files_created: List[str],
    ) -> Dict[str, Any]:
        """
        Save generated files from E2B sandbox to static folder for testing/inspection.
        
        Mirrors the pattern used in streaming_operations.py:
        - Creates static/{project_uid} directory
        - Reads each file from sandbox
        - Writes to local filesystem
        - Creates a manifest file (project.json)
        
        Args:
            sandbox: Active E2B sandbox containing generated files
            project_uid: Unique project identifier
            files_created: List of file paths created in sandbox
            
        Returns:
            Dict with save summary (saved_count, base_dir, manifest_path)
        """
        try:
            # Create base directory for this project
            base_dir = Path(STATIC_FILES_PATH) / project_uid
            base_dir.mkdir(parents=True, exist_ok=True)
            
            logger.info(f"💾 Saving {len(files_created)} files to {base_dir}")
            
            saved_files = []
            saved_count = 0
            
            for file_path in files_created:
                try:
                    # Read file content from sandbox
                    content = await sandbox.read_file(file_path)
                    
                    # Create full local path
                    local_file_path = base_dir / file_path.lstrip("/")
                    
                    # Create parent directories
                    local_file_path.parent.mkdir(parents=True, exist_ok=True)
                    
                    # Write file to disk
                    local_file_path.write_text(content, encoding="utf-8")
                    
                    saved_files.append({
                        "path": file_path,
                        "size_bytes": len(content.encode("utf-8")),
                        "local_path": str(local_file_path.relative_to(base_dir)),
                    })
                    saved_count += 1
                    
                    if saved_count % 10 == 0:
                        logger.debug(f"Saved {saved_count}/{len(files_created)} files...")
                        
                except Exception as file_exc:
                    logger.warning(f"Failed to save {file_path}: {file_exc}")
                    continue
            
            # Create manifest file
            manifest = {
                "project_uid": project_uid,
                "files": saved_files,
                "file_count": saved_count,
                "created_at": time.time(),
            }
            
            manifest_path = base_dir / "project.json"
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            
            logger.info(f"✅ Successfully saved {saved_count}/{len(files_created)} files to static/{project_uid}")
            
            return {
                "saved_count": saved_count,
                "total_files": len(files_created),
                "base_dir": str(base_dir),
                "manifest_path": str(manifest_path),
            }
            
        except Exception as exc:
            logger.error(f"Failed to save files to static folder: {exc}")
            raise

    # ------------------------------------------------------------------
    # LLM Caller Factory
    # ------------------------------------------------------------------

    # SAV tag definitions: (tag_name, emitter_method_name)
    _SAV_TAGS = ("thought", "reasoning", "suggestions")

    def _make_llm_caller(self, context: AgentContext, event_emitter=None):
        """
        Create an async function that streams the Anthropic Claude API,
        emitting SAV thought/reasoning/suggestions events progressively.

        Supports **pipelined tool execution**: if a `tool_ready_callback`
        kwarg is provided, each completed `tool_use` block is fired to
        the callback immediately while the LLM keeps streaming the next
        block.  This lets `pnpm install` run while the LLM generates
        application files, saving 10-30 seconds of wall-clock time.
        """
        # Compiled SAV tag patterns: {name: (start_re, end_re)}
        sav_patterns = {
            tag: (
                re.compile(rf'<sav{tag}>', re.IGNORECASE),
                re.compile(rf'</sav{tag}>', re.IGNORECASE),
            )
            for tag in self._SAV_TAGS
        }

        async def call_llm(
            messages: List[Dict[str, Any]],
            tools: List[Dict[str, Any]],
            model: str = "claude-sonnet-4-5-20250929",
            tool_ready_callback=None,
            text_stream_callback=None,
        ) -> Dict[str, Any]:
            try:
                # Separate system prompt from conversation messages
                system_content = ""
                api_messages: List[Dict[str, Any]] = []
                for msg in messages:
                    if msg.get("role") == "system":
                        system_content = msg["content"]
                    else:
                        api_messages.append(msg)

                api_key = context.model_manager.providers['claude'].api_key
                client = anthropic.AsyncAnthropic(api_key=api_key)

                content_blocks: List[Dict[str, Any]] = []
                text_buf = ""
                tool_json_buf = ""
                tool_block: Optional[Dict[str, Any]] = None
                input_tokens = output_tokens = 0
                stop_reason = "end_turn"
                sav_last = {tag: "" for tag in self._SAV_TAGS}

                # Background tasks for pipelined tool execution
                _pipelined_tasks: List[asyncio.Task] = []

                async with client.messages.stream(
                    model=model,
                    max_tokens=32768,  # Must be large — single write_files_batch with ALL app files
                    system=system_content,
                    messages=api_messages,
                    tools=tools,
                ) as stream:
                    async for event in stream:
                        if event.type == "content_block_start":
                            block = event.content_block
                            if block.type == "text":
                                text_buf = ""
                            elif block.type == "tool_use":
                                tool_block = {
                                    "type": "tool_use", "id": block.id,
                                    "name": block.name, "input": {},
                                }
                                tool_json_buf = ""

                        elif event.type == "content_block_delta":
                            delta = event.delta
                            if delta.type == "text_delta":
                                text_buf += delta.text
                                if event_emitter:
                                    sav_last = await self._emit_sav_deltas(
                                        text_buf, event_emitter, sav_patterns, sav_last,
                                    )
                                # Real-time file detection from text stream
                                if text_stream_callback:
                                    await text_stream_callback(text_buf)
                            elif delta.type == "input_json_delta":
                                tool_json_buf += delta.partial_json

                        elif event.type == "content_block_stop":
                            if text_buf:
                                content_blocks.append({"type": "text", "text": text_buf})
                                text_buf = ""
                            elif tool_block is not None:
                                try:
                                    tool_block["input"] = (
                                        json.loads(tool_json_buf) if tool_json_buf else {}
                                    )
                                except Exception:
                                    tool_block["input"] = {}
                                content_blocks.append(tool_block)

                                # ── Pipelined execution ──────────────
                                # Fire the completed tool to the executor
                                # while the LLM streams the next block.
                                if tool_ready_callback is not None:
                                    task = asyncio.create_task(
                                        tool_ready_callback(tool_block)
                                    )
                                    _pipelined_tasks.append(task)

                                tool_block = None
                                tool_json_buf = ""

                        elif event.type == "message_delta":
                            stop_reason = getattr(event.delta, "stop_reason", "end_turn") or "end_turn"

                        elif event.type == "message_start":
                            usage = getattr(event.message, "usage", None)
                            if usage:
                                input_tokens = getattr(usage, "input_tokens", 0)

                    final_message = await stream.get_final_message()
                    if final_message and final_message.usage:
                        input_tokens = final_message.usage.input_tokens
                        output_tokens = final_message.usage.output_tokens

                # Wait for any pipelined tool executions to finish
                if _pipelined_tasks:
                    await asyncio.gather(*_pipelined_tasks, return_exceptions=True)

                # Log final SAV content (no is_done=True emission - frontend handles completion)
                full_text = " ".join(
                    b["text"] for b in content_blocks if b.get("type") == "text"
                )
                for tag, (start_re, end_re) in sav_patterns.items():
                    content = self._extract_sav_content(full_text, start_re, end_re)
                    if content:
                        logger.info(f"[SAV {tag.upper()}]\n{content}")

                return {
                    "content": content_blocks,
                    "stop_reason": stop_reason,
                    "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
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
        return (after[:end_m.start()] if end_m else after).strip()

    @staticmethod
    async def _emit_sav_deltas(
        buffer: str,
        emitter,
        sav_patterns: Dict,
        sav_last: Dict[str, str],
    ) -> Dict[str, str]:
        """
        Emit incremental SAV tag events as text deltas arrive.
        Returns updated sav_last tracking dict.
        
        Note: Always emits is_done=False - frontend handles completion state.
        """
        updated = dict(sav_last)
        for tag, (start_re, end_re) in sav_patterns.items():
            start_m = start_re.search(buffer)
            if not start_m:
                continue
            after = buffer[start_m.end():]
            end_m = end_re.search(after)
            content = (after[:end_m.start()] if end_m else after).strip()
            if content and content != sav_last[tag]:
                new_delta = content[len(sav_last[tag]):]
                if new_delta.strip():
                    emit_fn = getattr(emitter, tag)
                    # Always emit is_done=False during streaming
                    await emit_fn(new_delta, is_done=False)
                updated[tag] = content
        return updated

    def _make_haiku_caller(self, context: AgentContext):
        """Create an async function for Haiku calls (context compression).

        Uses the raw Anthropic SDK (not ModelManager) because:
        - Haiku model is not registered in ModelManager providers
        - Context compression needs no system prompt
        - Must stay async-native (no thread pool overhead)
        """

        async def call_haiku(prompt: str) -> str:
            try:
                api_key = context.model_manager.providers['claude'].api_key
                client = anthropic.AsyncAnthropic(api_key=api_key)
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
