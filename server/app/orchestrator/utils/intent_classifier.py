"""
utils/intent_classifier.py
===========================
Standalone intent classification and pipeline routing.

This module is NOT a LangGraph agent — it runs BEFORE the graph is built.
The orchestrator calls ``IntentClassifier.intent_route()`` to determine
which pipeline + agents to execute, then passes the intent output into
the graph state so downstream agents can read it.

Usage::

    from app.orchestrator.utils.intent_classifier import intent_classifier

    result = await intent_classifier.intent_route(
        prompt="Build me a portfolio website",
        session_id="proj_abc",
        project_uid="proj_abc",
        user_id=42,
        metadata={},
    )

    pipeline_name = result.pipeline_name      # "website_full"
    intent_output = result.intent_output      # 60+ field dict
    agent_names   = result.agent_names        # ["design_agent", ...]
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..agents.intent_agent.schema import IntentOutput
from ..agents.intent_agent.validator import validate_intent_input, validate_intent_output
from ..agents.intent_agent.route import PIPELINE_MAP as ROUTE_PIPELINE_MAP, PIPELINE_AGENTS as ROUTE_PIPELINE_AGENTS, intent_router
from .prompts import SYSTEM_PROMPT, build_user_prompt, build_retry_prompt
from .trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# Maximum LLM retries on output validation failure
_MAX_RETRIES = 2


# ---------------------------------------------------------------------------
# Pipeline definitions — re-export from route.py for orchestrator imports
# ---------------------------------------------------------------------------

PIPELINE_MAP = ROUTE_PIPELINE_MAP
PIPELINE_AGENTS = ROUTE_PIPELINE_AGENTS


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class IntentRouteResult:
    """Result of intent classification + pipeline routing."""

    pipeline_name: Optional[str]
    intent_output: Dict[str, Any]
    agent_names: List[str] = field(default_factory=list)
    should_continue: bool = True
    reason: str = ""
    stop_on_failure: bool = True


# ---------------------------------------------------------------------------
# JSON extraction helper
# ---------------------------------------------------------------------------

def _extract_json(raw: str) -> str:
    """Extract JSON from LLM response, stripping markdown fences if present."""
    text = raw.strip()
    if text.startswith("```"):
        first_newline = text.index("\n") if "\n" in text else len(text)
        text = text[first_newline + 1:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    return text


# ---------------------------------------------------------------------------
# IntentClassifier
# ---------------------------------------------------------------------------

class IntentClassifier:
    """
    Standalone intent classification and pipeline routing.

    Combines:
      - LLM-based intent classification (from IntentAgent logic)
      - Pipeline routing (from IntentRouter logic)
      - Input / output validation

    Public API:
      - ``intent_route()`` — full pipeline: validate → LLM → parse → validate → route
      - ``resolve_pipeline()`` — given an intent output dict, return pipeline name + agents

    Internal:
      - ``_call_llm()`` — must be provided or overridden (see below)
      - ``_resolve_pipeline()`` — maps intent output → (pipeline_name, agent_names)
    """

    def __init__(self, llm_caller=None):
        """
        Args:
            llm_caller: An async callable ``(prompt: str) -> str`` that calls
                        the LLM and returns the raw text response.
                        If not provided, ``_call_llm`` must be overridden.
        """
        self._llm_caller = llm_caller

    # ------------------------------------------------------------------
    # Public: full intent route
    # ------------------------------------------------------------------

    async def intent_route(
        self,
        prompt: str,
        session_id: str,
        project_uid: str,
        user_id: int,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> IntentRouteResult:
        """
        Full intent classification pipeline.

        Steps:
            1. Layer 1 input validation (PII, injection, length)
            2. Build LLM prompt with context
            3. Call LLM + parse JSON + Layer 3 output validation (with retries)
            4. Route the validated intent output to a pipeline

        Returns:
            IntentRouteResult with pipeline_name, intent_output, agent_names
        """
        metadata = metadata or {}
        logger.info(f"[intent_classifier] STARTED session={session_id}")

        # ── Layer 1: Input validation ────────────────────────────────
        input_result = validate_intent_input(prompt)
        if input_result.pii_warnings:
            logger.warning(f"[intent_classifier] PII detected and stripped: {input_result.pii_warnings}")
            prompt = input_result.cleaned_prompt or prompt

        if not input_result.passed:
            logger.warning(f"[intent_classifier] Input validation failed: [{input_result.error_code}] {input_result.error_message}")
            fallback = self._fallback_output(prompt, error=f"[{input_result.error_code}] {input_result.error_message}")
            return IntentRouteResult(
                pipeline_name=None,
                intent_output=fallback,
                should_continue=False,
                reason=input_result.error_message or "Input validation failed",
            )

        # ── Gather context for prompt enrichment ─────────────────────
        project_memory = metadata.get("project_memory")
        user_context = metadata.get("user_context")
        conversation_history = metadata.get("conversation_history")
        memory_age_days = metadata.get("project_memory_age_days")
        has_project_memory = project_memory is not None

        # ── Build the full LLM prompt ────────────────────────────────
        user_prompt = build_user_prompt(
            prompt=prompt,
            project_memory=project_memory,
            user_context=user_context,
            conversation_history=conversation_history,
            memory_age_days=memory_age_days,
        )
        full_prompt = f"{SYSTEM_PROMPT}\n\n---\nUSER MESSAGE:\n{user_prompt}"

        # ── Initial LLM call ─────────────────────────────────────────
        logger.info("[intent_classifier] Calling LLM for intent classification")
        raw_content = await self._call_llm(full_prompt)

        # ── Parse + Validate loop (with retries) ─────────────────────
        intent_output: Optional[IntentOutput] = None
        last_raw = raw_content
        attempt = 1

        for attempt in range(1, _MAX_RETRIES + 2):  # attempts 1, 2, 3
            # Parse JSON
            try:
                json_str = _extract_json(last_raw)
                parsed = json.loads(json_str)
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning(f"[intent_classifier] JSON parse failed (attempt {attempt}): {exc}")
                if attempt > _MAX_RETRIES:
                    logger.error("[intent_classifier] All retries exhausted -- JSON never parsed")
                    fallback = self._fallback_output(prompt, error=f"JSON parse error: {exc}")
                    return self._resolve_pipeline(fallback)

                retry_prompt = build_retry_prompt(
                    original_prompt=prompt,
                    failed_output=last_raw[:2000],
                    errors=[{"code": "E_JSON_PARSE", "message": str(exc)}],
                    attempt_number=attempt + 1,
                )
                full_retry = f"{SYSTEM_PROMPT}\n\n---\n{retry_prompt}"
                last_raw = await self._call_llm(full_retry)
                continue

            # Validate against Pydantic schema
            try:
                intent_output = IntentOutput(**parsed)
            except Exception as exc:
                logger.warning(f"[intent_classifier] Schema validation failed (attempt {attempt}): {exc}")
                if attempt > _MAX_RETRIES:
                    logger.error("[intent_classifier] All retries exhausted -- schema invalid")
                    fallback = self._fallback_output(prompt, error=f"Schema error: {exc}")
                    return self._resolve_pipeline(fallback)

                retry_prompt = build_retry_prompt(
                    original_prompt=prompt,
                    failed_output=last_raw[:2000],
                    errors=[{"code": "E_SCHEMA", "message": str(exc)}],
                    attempt_number=attempt + 1,
                )
                full_retry = f"{SYSTEM_PROMPT}\n\n---\n{retry_prompt}"
                last_raw = await self._call_llm(full_retry)
                continue

            # Layer 3: Semantic validation (16 rules)
            validation = validate_intent_output(
                intent_output,
                has_project_memory=has_project_memory,
            )

            if validation.passed:
                logger.info(
                    f"[intent_classifier] Validation passed on attempt {attempt} -- "
                    f"intent={intent_output.intent} mode={intent_output.request_mode} "
                    f"complexity={intent_output.complexity}"
                )
                break

            logger.warning(
                f"[intent_classifier] Output validation failed (attempt {attempt}): "
                f"{len(validation.errors)} errors"
            )
            if attempt > _MAX_RETRIES:
                logger.error(
                    f"[intent_classifier] All retries exhausted -- returning with "
                    f"{len(validation.errors)} validation errors"
                )
                break

            error_dicts = [
                {"code": e.code, "message": e.message} for e in validation.errors
            ]
            retry_prompt = build_retry_prompt(
                original_prompt=prompt,
                failed_output=json_str[:2000],
                errors=error_dicts,
                attempt_number=attempt + 1,
            )
            full_retry = f"{SYSTEM_PROMPT}\n\n---\n{retry_prompt}"
            last_raw = await self._call_llm(full_retry)

        # ── Build final output + route to pipeline ───────────────────
        if intent_output is None:
            fallback = self._fallback_output(prompt, error="Failed to produce valid output")
            return self._resolve_pipeline(fallback)

        output_dict = intent_output.model_dump()

        logger.info("[intent_classifier] COMPLETED -- routing to pipeline")
        return self._resolve_pipeline(output_dict)

    # ------------------------------------------------------------------
    # Public: resolve pipeline from an existing intent output
    # ------------------------------------------------------------------

    def resolve_pipeline(self, intent_output: Dict[str, Any]) -> IntentRouteResult:
        """
        Given an already-classified intent output dict, determine
        the pipeline name and agent list.

        This is the public wrapper around ``_resolve_pipeline()``.

        Args:
            intent_output: A dict conforming to IntentOutput schema.

        Returns:
            IntentRouteResult with pipeline_name, agent_names, intent_output.
        """
        return self._resolve_pipeline(intent_output)

    # ------------------------------------------------------------------
    # Internal: pipeline routing
    # ------------------------------------------------------------------

    def _resolve_pipeline(self, intent_output: Dict[str, Any]) -> IntentRouteResult:
        """
        Use the intent_router to route the intent output, then map
        to an IntentRouteResult for the orchestrator.
        """
        # Apply routing via intent_router (adds 'routing' block)
        routed = intent_router.route(intent_output)
        routing = routed.get("routing", {})

        if not routing.get("should_continue", False):
            logger.info(f"[intent_classifier] No pipeline — {routing.get('reason', 'unknown')}")
            return IntentRouteResult(
                pipeline_name=None,
                intent_output=routed,
                should_continue=False,
                reason=routing.get("reason", "No pipeline triggered"),
            )

        pipeline_name = routing.get("pipeline_name", "full_simple")
        agents = list(PIPELINE_AGENTS.get(pipeline_name, []))

        # Inject research_agent if not already present and research_agent=true
        if routed.get("research_agent") and "research_agent" not in agents:
            agents.insert(0, "research_agent")

        logger.info(f"[intent_classifier] {routing.get('reason')} | pipeline={pipeline_name} agents={agents}")

        return IntentRouteResult(
            pipeline_name=pipeline_name,
            intent_output=routed,
            agent_names=agents,
            should_continue=True,
            reason=routing.get("reason", ""),
            stop_on_failure=True,
        )

    # ------------------------------------------------------------------
    # Internal: LLM call
    # ------------------------------------------------------------------

    async def _call_llm(self, prompt: str) -> str:
        """
        Call the LLM with the given prompt.

        Override this method or provide ``llm_caller`` in the constructor.
        """
        if self._llm_caller is None:
            raise NotImplementedError(
                "IntentClassifier requires an llm_caller. "
                "Pass one to __init__ or override _call_llm()."
            )
        return await self._llm_caller(prompt)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_route_result(
        pipeline: Dict[str, Any],
        intent_output: Dict[str, Any],
        research: Dict[str, Any],
        reason: str,
    ) -> IntentRouteResult:
        """Build an IntentRouteResult from a pipeline definition."""
        agents = list(pipeline.get("agents", []))

        # Inject research_agent if not already present
        if "research_agent" not in agents:
            agents.insert(0, "research_agent")
        # TODO: Re-enable conditional research_agent removal later
        # elif not research.get("should_call") and "research_agent" in agents:
        #     agents.remove("research_agent")

        logger.info(f"[intent_classifier] {reason} | agents={agents}")

        return IntentRouteResult(
            pipeline_name=pipeline.get("name", "build"),
            intent_output=intent_output,
            agent_names=agents,
            should_continue=True,
            reason=reason,
            stop_on_failure=pipeline.get("stop_on_failure", True),
        )

    @staticmethod
    def _fallback_output(prompt: str, error: str) -> Dict[str, Any]:
        """
        Return a minimal safe IntentOutput dict when LLM/parsing fails entirely.
        """
        logger.error(f"[intent_classifier] Returning fallback output -- {error}")
        fallback = IntentOutput(
            intent="new_project",
            business_type="other",
            complexity="simple",
            valid_prompt=True,
        )
        output = fallback.model_dump()
        return output


# ---------------------------------------------------------------------------
# Module-level singleton (wired to ModelManager)
# ---------------------------------------------------------------------------

async def _default_llm_caller(prompt: str) -> str:
    """Async wrapper around ModelManager.generate_content (sync)."""
    import asyncio
    from app.utils.model_manager import ModelManager

    mm = ModelManager()
    content, _meta = await asyncio.to_thread(
        mm.generate_content, prompt, "claude"
    )
    return content


intent_classifier = IntentClassifier(llm_caller=_default_llm_caller)
