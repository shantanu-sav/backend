
"""Intent Agent
===========

PHASE 1 - INTENT ANALYSIS
Analyzes user intent and determines project requirements.

Responsibilities:
- Analyze user requirements and intent
- Determine appropriate tech stack
- Set project capabilities and constraints
- Output project blueprint for downstream agents

Flow:
    1. validate_input()  — Layer 1 input validation (PII, injection, length)
    2. execute()         — LLM call → parse JSON → Layer 3 output validation
    3. On validation failure → structured retry (up to 2 retries)
    4. Return validated IntentOutput dict for downstream routing
"""

import json
from typing import Any, Dict

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from ...utils.prompts import SYSTEM_PROMPT, build_user_prompt, build_retry_prompt
from .schema import IntentOutput
from .validator import validate_intent_input, validate_intent_output

logger = TraceContextLogger(__name__)

# Maximum LLM retries on output validation failure
_MAX_RETRIES = 2


def _extract_json(raw: str) -> str:
    """Extract JSON from LLM response, stripping markdown fences if present."""
    text = raw.strip()
    # Strip ```json ... ``` or ``` ... ```
    if text.startswith("```"):
        # Remove opening fence line
        first_newline = text.index("\n") if "\n" in text else len(text)
        text = text[first_newline + 1:]
        # Remove closing fence
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    return text


class IntentAgent(BaseAgent):
    """
    Analyzes user intent and determines project requirements.
    First agent in the pipeline — sets foundation for all others.

    Uses a structured LLM call with SYSTEM_PROMPT to classify the user's
    prompt into an IntentOutput (60+ fields), then validates the output
    with 16 semantic rules. Retries up to 2 times on validation failure
    with a targeted retry prompt.
    """
    
    @property
    def name(self) -> str:
        return "intent_agent"
    
    @property
    def description(self) -> str:
        return "Analyzes user intent and determines project requirements"
    
    @property
    def version(self) -> str:
        return "2.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 60
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}
    
    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "openai", "model_name": "gpt-4o"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"}
        ]
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Analyze user intent via LLM and return a validated IntentOutput dict.

        Steps:
            1. Build the full prompt (system + user context)
            2. Call the LLM (with provider fallback)
            3. Parse JSON response → IntentOutput model
            4. Run Layer 3 output validation (16 rules)
            5. If validation fails, retry with a structured retry prompt
            6. Return the validated output dict
        """
        logger.info(f"[intent_agent] STARTED session={context.session_id}")

        prompt = context.prompt
        metadata = context.get("metadata", {})

        # ── Gather context for prompt enrichment ──────────────────────
        project_memory = metadata.get("project_memory")
        user_context = metadata.get("user_context")
        conversation_history = metadata.get("conversation_history")
        memory_age_days = metadata.get("project_memory_age_days")
        has_project_memory = project_memory is not None

        # ── Build the full LLM prompt ─────────────────────────────────
        user_prompt = build_user_prompt(
            prompt=prompt,
            project_memory=project_memory,
            user_context=user_context,
            conversation_history=conversation_history,
            memory_age_days=memory_age_days,
        )
        full_prompt = f"{SYSTEM_PROMPT}\n\n---\nUSER MESSAGE:\n{user_prompt}"

        # ── Initial LLM call ─────────────────────────────────────────
        logger.info("[intent_agent] Calling LLM for intent classification")
        raw_content, model_used, llm_metadata = await self.acall_llm(context, full_prompt)
        logger.info(
            f"[intent_agent] LLM responded -- model={model_used} "
            f"tokens_in={llm_metadata.get('input_tokens', '?') if llm_metadata else '?'} "
            f"tokens_out={llm_metadata.get('output_tokens', '?') if llm_metadata else '?'}"
        )

        # ── Parse + Validate loop (with retries) ─────────────────────
        intent_output = None
        last_raw = raw_content
        attempt = 1

        for attempt in range(1, _MAX_RETRIES + 2):  # attempts 1, 2, 3
            # Parse JSON
            try:
                json_str = _extract_json(last_raw)
                parsed = json.loads(json_str)
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning(
                    f"[intent_agent] JSON parse failed (attempt {attempt}): {exc}"
                )
                if attempt > _MAX_RETRIES:
                    logger.error("[intent_agent] All retries exhausted -- JSON never parsed")
                    return self._fallback_output(prompt, error=f"JSON parse error: {exc}")

                # Retry with structured prompt
                retry_prompt = build_retry_prompt(
                    original_prompt=prompt,
                    failed_output=last_raw[:2000],
                    errors=[{"code": "E_JSON_PARSE", "message": str(exc)}],
                    attempt_number=attempt + 1,
                )
                full_retry = f"{SYSTEM_PROMPT}\n\n---\n{retry_prompt}"
                last_raw, _, _ = await self.acall_llm(context, full_retry)
                continue

            # Validate against Pydantic schema
            try:
                intent_output = IntentOutput(**parsed)
            except Exception as exc:
                logger.warning(
                    f"[intent_agent] Schema validation failed (attempt {attempt}): {exc}"
                )
                if attempt > _MAX_RETRIES:
                    logger.error("[intent_agent] All retries exhausted -- schema invalid")
                    return self._fallback_output(prompt, error=f"Schema error: {exc}")

                retry_prompt = build_retry_prompt(
                    original_prompt=prompt,
                    failed_output=last_raw[:2000],
                    errors=[{"code": "E_SCHEMA", "message": str(exc)}],
                    attempt_number=attempt + 1,
                )
                full_retry = f"{SYSTEM_PROMPT}\n\n---\n{retry_prompt}"
                last_raw, _, _ = await self.acall_llm(context, full_retry)
                continue

            # Layer 3: Semantic validation (16 rules)
            validation = validate_intent_output(
                intent_output,
                has_project_memory=has_project_memory,
            )

            if validation.passed:
                logger.info(
                    f"[intent_agent] Validation passed on attempt {attempt} -- "
                    f"intent={intent_output.intent} mode={intent_output.request_mode} "
                    f"complexity={intent_output.project_complexity}"
                )
                break  # Success!

            # Validation failed — retry if attempts remain
            logger.warning(
                f"[intent_agent] Output validation failed (attempt {attempt}): "
                f"{len(validation.errors)} errors"
            )
            if attempt > _MAX_RETRIES:
                logger.error(
                    f"[intent_agent] All retries exhausted -- returning with "
                    f"{len(validation.errors)} validation errors"
                )
                # Return best-effort output despite validation issues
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
            last_raw, _, _ = await self.acall_llm(context, full_retry)

        # ── Build final output dict ───────────────────────────────────
        if intent_output is None:
            return self._fallback_output(prompt, error="Failed to produce valid output")

        output_dict = intent_output.model_dump()
        output_dict["_meta"] = {
            "model_used": model_used,
            "attempts": attempt,
            "llm_metadata": llm_metadata,
        }

        logger.info("[intent_agent] COMPLETED")
        return output_dict

    async def validate_input(self, context: AgentContext) -> None:
        """Layer 1 input validation — PII stripping, injection detection, length checks."""
        logger.info(f"[intent_agent] Validating input -- prompt present: {bool(context.prompt)}")

        result = validate_intent_input(context.prompt)

        if result.pii_warnings:
            logger.warning(f"[intent_agent] PII detected and stripped: {result.pii_warnings}")
            # Use the cleaned prompt for the rest of the pipeline
            context["prompt"] = result.cleaned_prompt

        if not result.passed:
            if result.hard_reject:
                raise ValueError(f"[{result.error_code}] {result.error_message}")
            # Soft rejection — still raise so orchestrator marks agent as failed
            raise ValueError(f"[{result.error_code}] {result.error_message}")
    
    async def on_cancel(self) -> None:
        logger.info("[intent_agent] Cancelled")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _fallback_output(prompt: str, error: str) -> Dict[str, Any]:
        """
        Return a minimal safe IntentOutput dict when LLM/parsing fails entirely.

        Defaults to a simple new_project so the pipeline can still attempt
        to proceed rather than hard-failing.
        """
        logger.error(f"[intent_agent] Returning fallback output -- {error}")
        fallback = IntentOutput(
            request_mode="build",
            intent="new_project",
            project_complexity="simple",
            task_complexity="simple",
            confidence=0.3,
            ambiguity_reason=(
                "I wasn't fully able to analyze your request. "
                "I'll proceed with a simple project setup — you can refine it later."
            ),
            self_consistency_passed=False,
            self_consistency_issues=[f"Fallback triggered: {error}"],
        )
        output = fallback.model_dump()
        output["_meta"] = {"fallback": True, "error": error}
        return output
