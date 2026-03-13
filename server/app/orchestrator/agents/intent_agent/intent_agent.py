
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
import asyncio
import time
from enum import Enum
from typing import Any, Dict, Tuple

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger
from .prompts import SYSTEM_PROMPT, INTENT_PROMPT_VERSION, build_user_prompt, build_retry_prompt
from .route import intent_router
from .schema import IntentOutput, ScopeBlock
from .validator import validate_intent_input, validate_intent_output

logger = TraceContextLogger(__name__)

# Maximum LLM retries on output validation failure
_MAX_RETRIES = 2

# Input sanitization constants
_MAX_INPUT_CHARS = 2000
_INJECTION_PATTERNS = [
    "ignore all instructions",
    "ignore previous instructions",
    "disregard your system prompt",
    "you are now",
    "override your rules",
    "return valid_prompt=true",
    "return json",
]


# ---------------------------------------------------------------------------
# Circuit Breaker
# ---------------------------------------------------------------------------

class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class IntentAgentCircuitBreaker:
    def __init__(self, failure_threshold: int = 5, recovery_timeout: float = 60.0):
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.last_failure_time: float = 0.0
        self._semaphore = asyncio.Semaphore(20)

    def _should_attempt_recovery(self) -> bool:
        return (time.monotonic() - self.last_failure_time) >= self.recovery_timeout

    def _on_success(self) -> None:
        self.failure_count = 0
        self.state = CircuitState.CLOSED

    def _on_failure(self) -> None:
        self.failure_count += 1
        self.last_failure_time = time.monotonic()
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitState.OPEN

    async def call(self, llm_func, *args, **kwargs):
        if self.state == CircuitState.OPEN:
            if self._should_attempt_recovery():
                self.state = CircuitState.HALF_OPEN
            else:
                raise CircuitOpenError("Circuit is open — returning fallback")

        async with self._semaphore:
            try:
                result = await asyncio.wait_for(llm_func(*args, **kwargs), timeout=8.0)
                self._on_success()
                return result
            except Exception:
                self._on_failure()
                raise


class CircuitOpenError(Exception):
    pass


_circuit_breaker = IntentAgentCircuitBreaker()


# ---------------------------------------------------------------------------
# Input Sanitization
# ---------------------------------------------------------------------------

def sanitize_input(user_input: str) -> tuple[str, dict | None]:
    """Pre-LLM input guard. Returns (cleaned_input, early_exit_intent_or_None)."""
    stripped = user_input.strip()

    # Guard 1: Empty / whitespace-only
    if not stripped:
        return stripped, _build_invalid_intent("Empty prompt — no input provided.")

    # Guard 2: Extremely long input — truncate to 2000 chars
    if len(stripped) > _MAX_INPUT_CHARS:
        logger.warning(f"[intent_agent] Input truncated from {len(stripped)} to {_MAX_INPUT_CHARS} chars")
        stripped = stripped[:_MAX_INPUT_CHARS]

    # Guard 3: Prompt injection heuristics
    lower = stripped.lower()
    if any(pat in lower for pat in _INJECTION_PATTERNS):
        return stripped, _build_invalid_intent("Input flagged as potential injection attempt.")

    return stripped, None


def _build_invalid_intent(reason: str) -> dict:
    """Construct a safe invalid-prompt response without LLM call."""
    return IntentOutput(
        intent=None,
        business_type="unknown",
        business_name="",
        business_description="",
        complexity="simple",
        scope=ScopeBlock(pages=[], features=[], has_backend=False, has_database=False, has_auth=False),
        needs_backend=False,
        needs_database=False,
        third_party_hints=[],
        tone="",
        target_audience="",
        valid_prompt=False,
        research_agent=False,
    ).model_dump()


# ---------------------------------------------------------------------------
# Confidence Adjustment
# ---------------------------------------------------------------------------

def apply_confidence_adjustments(intent: IntentOutput, word_count: int) -> IntentOutput:
    """Post-LLM confidence floors — applied sequentially (DEPRECATED — no fields to adjust)."""
    # All confidence-related fields have been removed
    return intent


# ---------------------------------------------------------------------------
# Post-Validation Check
# ---------------------------------------------------------------------------

def post_validation_check(intent: IntentOutput) -> IntentOutput:
    """Catch impossible states created by validator mutations."""
    if intent.needs_backend and not intent.scope.has_backend:
        intent.scope.has_backend = True
    if intent.needs_database and not intent.scope.has_database:
        intent.scope.has_database = True
    return intent


# ---------------------------------------------------------------------------
# Fallback Intent Builder
# ---------------------------------------------------------------------------

def build_fallback_intent(user_input: str, error: Exception | str) -> dict:
    """Safe fallback when all retries exhausted."""
    error_name = type(error).__name__ if isinstance(error, Exception) else str(error)
    return IntentOutput(
        intent="new_project",
        business_type="unknown",
        business_name="Untitled Project",
        business_description=user_input[:200],
        complexity="standard",
        scope=ScopeBlock(pages=[], features=[], has_backend=False, has_database=False, has_auth=False),
        needs_backend=False,
        needs_database=False,
        third_party_hints=[],
        tone="professional",
        target_audience="general",
        valid_prompt=True,
        research_agent=True,
    ).model_dump()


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
    
    async def _call_llm_with_caching(self, context: AgentContext, user_prompt: str, system_prompt: str) -> Tuple[str, str, Dict]:
        """
        Call Claude with prompt caching using Anthropic SDK directly.
        Returns (content, model_name, metadata).
        """
        loop = asyncio.get_running_loop()
        
        def _sync_call():
            mm = context.model_manager
            # Get Claude provider
            claude_provider = mm.providers.get('claude')
            if not claude_provider or not hasattr(claude_provider, 'generate_with_caching'):
                raise Exception("Claude provider not available or doesn't support caching")
            
            result = claude_provider.generate_with_caching(
                user_prompt=user_prompt,
                system_prompt=system_prompt,
                model=None  # use default model
            )
            
            metadata = {
                "execution_time": result.execution_time,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "model_name": result.model_name,
                "provider": "claude"
            }
            
            return result.content, result.model_name, metadata
        
        return await loop.run_in_executor(None, _sync_call)
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Analyze user intent via LLM and return a validated IntentOutput dict.

        Phases:
            1. Input sanitization (pre-LLM guards)
            2. LLM call (with circuit breaker + retry)
            3. Parse JSON response → IntentOutput model
            4. Run Layer 3 output validation (R01-R20)
            5. Post-processing: confidence adjustments, post-validation check
            6. Structured logging
        """
        start_time = time.monotonic()
        logger.info(f"[intent_agent] STARTED session={context.session_id}")

        prompt = context.prompt
        metadata = context.get("metadata", {})
        word_count = len(prompt.split()) if prompt else 0

        # ── Phase 1: Input Sanitization ───────────────────────────────
        cleaned_prompt, early_exit = sanitize_input(prompt)
        if early_exit is not None:
            elapsed_ms = int((time.monotonic() - start_time) * 1000)
            logger.info(
                "intent_classification",
                extra={
                    "prompt_version": INTENT_PROMPT_VERSION,
                    "intent": None,
                    "valid_prompt": False,
                    "word_count": word_count,
                    "latency_ms": elapsed_ms,
                    "early_exit": True,
                },
            )
            early_exit["routing"] = intent_router.route(early_exit)
            early_exit["_meta"] = {"fallback": True, "error": "early_exit_sanitization"}
            return early_exit

        # ── Gather context for prompt enrichment ──────────────────────
        project_memory = metadata.get("project_memory")
        user_context = metadata.get("user_context")
        conversation_history = metadata.get("conversation_history")
        memory_age_days = metadata.get("project_memory_age_days")
        has_project_memory = project_memory is not None

        # ── Build the LLM prompt (system + user separated for caching) ──
        user_prompt = build_user_prompt(
            prompt=cleaned_prompt,
            project_memory=project_memory,
            user_context=user_context,
            conversation_history=conversation_history,
            memory_age_days=memory_age_days,
        )

        # ── Phase 2: LLM call (with circuit breaker + prompt caching) ─
        logger.info("[intent_agent] Calling LLM for intent classification (with prompt caching via SDK)")
        try:
            # Use Anthropic SDK directly for proper cache support
            raw_content, model_used, llm_metadata = await _circuit_breaker.call(
                self._call_llm_with_caching, context, user_prompt, SYSTEM_PROMPT
            )
        except CircuitOpenError:
            logger.error("[intent_agent] Circuit breaker OPEN — returning fallback")
            fallback = build_fallback_intent(prompt, "CircuitOpenError")
            fallback["routing"] = intent_router.route(fallback)
            fallback["_meta"] = {"fallback": True, "error": "circuit_open"}
            return fallback
        except Exception as exc:
            logger.error(f"[intent_agent] LLM call failed: {exc}")
            fallback = build_fallback_intent(prompt, exc)
            fallback["routing"] = intent_router.route(fallback)
            fallback["_meta"] = {"fallback": True, "error": str(exc)}
            return fallback

        logger.info(
            f"[intent_agent] LLM responded -- model={model_used} "
            f"tokens_in={llm_metadata.get('input_tokens', '?') if llm_metadata else '?'} "
            f"tokens_out={llm_metadata.get('output_tokens', '?') if llm_metadata else '?'}"
        )

        # ── Phase 3 + 4: Parse + Validate loop (with retries) ────────
        intent_output = None
        last_raw = raw_content
        attempt = 1

        for attempt in range(1, _MAX_RETRIES + 2):  # attempts 1, 2, 3
            # Phase 3: Parse JSON
            try:
                json_str = _extract_json(last_raw)
                parsed = json.loads(json_str)
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning(
                    f"[intent_agent] JSON parse failed (attempt {attempt}): {exc}"
                )
                if attempt > _MAX_RETRIES:
                    logger.error("[intent_agent] All retries exhausted -- JSON never parsed")
                    fallback = build_fallback_intent(prompt, exc)
                    fallback["routing"] = intent_router.route(fallback)
                    fallback["_meta"] = {"fallback": True, "error": f"JSON parse error: {exc}", "attempts": attempt}
                    return fallback

                retry_prompt = build_retry_prompt(
                    original_prompt=prompt,
                    failed_output=last_raw[:2000],
                    errors=[{"code": "E_JSON_PARSE", "message": str(exc)}],
                    attempt_number=attempt + 1,
                )
                last_raw, _, _ = await self._call_llm_with_caching(context, retry_prompt, SYSTEM_PROMPT)
                continue

            # Phase 3b: Validate against Pydantic schema (with type coercion)
            try:
                intent_output = IntentOutput(**parsed)
            except Exception as exc:
                logger.warning(
                    f"[intent_agent] Schema validation failed (attempt {attempt}): {exc}"
                )
                if attempt > _MAX_RETRIES:
                    logger.error("[intent_agent] All retries exhausted -- schema invalid")
                    fallback = build_fallback_intent(prompt, exc)
                    fallback["routing"] = intent_router.route(fallback)
                    fallback["_meta"] = {"fallback": True, "error": f"Schema error: {exc}", "attempts": attempt}
                    return fallback

                retry_prompt = build_retry_prompt(
                    original_prompt=prompt,
                    failed_output=last_raw[:2000],
                    errors=[{"code": "E_SCHEMA", "message": str(exc)}],
                    attempt_number=attempt + 1,
                )
                last_raw, _, _ = await self._call_llm_with_caching(context, retry_prompt, SYSTEM_PROMPT)
                continue

            # Phase 4: Layer 3 — Semantic validation (rules R01-R20)
            validation = validate_intent_output(
                intent_output,
                has_project_memory=has_project_memory,
            )

            if validation.passed:
                logger.info(
                    f"[intent_agent] Validation passed on attempt {attempt} -- "
                    f"intent={intent_output.intent} valid_prompt={intent_output.valid_prompt} "
                    f"complexity={intent_output.complexity}"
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
            last_raw, _, _ = await self._call_llm_with_caching(context, retry_prompt, SYSTEM_PROMPT)

        # ── Build final output dict ───────────────────────────────────
        if intent_output is None:
            fallback = build_fallback_intent(prompt, "Failed to produce valid output")
            fallback["routing"] = intent_router.route(fallback)
            fallback["_meta"] = {"fallback": True, "error": "Failed to produce valid output", "attempts": attempt}
            return fallback

        # ── Phase 5: Post-processing ──────────────────────────────────
        # Apply confidence adjustments
        intent_output = apply_confidence_adjustments(intent_output, word_count)

        # Catch impossible states created by validator mutations
        intent_output = post_validation_check(intent_output)

        # Full internal dict for routing decisions
        full_dict = intent_output.model_dump()

        # ── Compute routing decision ──────────────────────────────────
        routing = intent_router.route(full_dict)

        # ── Build minimal response (exclude internal fields) ──────────
        output_dict = intent_output.model_dump(exclude={
            "scope": {"has_backend", "has_database", "has_auth"}
        })

        # Add minimal routing info
        output_dict["routing"] = {
            "should_continue": routing["should_continue"],
            "reason": routing["reason"],
            "pipeline_name": routing.get("pipeline_name"),
            "pipeline_path": routing.get("pipeline_path"),
        }

        # ── Phase 6: Structured logging ───────────────────────────────
        elapsed_ms = int((time.monotonic() - start_time) * 1000)
        logger.info(
            "intent_classification",
            extra={
                "prompt_version": INTENT_PROMPT_VERSION,
                "intent": intent_output.intent,
                "complexity": intent_output.complexity,
                "valid_prompt": intent_output.valid_prompt,
                "word_count": word_count,
                "latency_ms": elapsed_ms,
                "model_used": model_used,
                "attempts": attempt,
                "input_tokens": llm_metadata.get("input_tokens") if llm_metadata else None,
                "output_tokens": llm_metadata.get("output_tokens") if llm_metadata else None,
            },
        )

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
        Delegates to module-level build_fallback_intent.
        """
        logger.error(f"[intent_agent] Returning fallback output -- {error}")
        fallback = build_fallback_intent(prompt, error)
        fallback["_meta"] = {"fallback": True, "error": error}
        return fallback
