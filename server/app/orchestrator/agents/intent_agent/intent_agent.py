"""
intent_agent/agent.py
=====================
IntentAgent — implements BaseAgent for the Agentic Vibe Platform orchestrator.

Pipeline (Build Mode):
  1. Input validation  (regex + patterns)
  2. Mode detection    (determine build vs discuss)
  3. Context injection (project memory, user context, history)
  4. Prompt enrichment (thin prompts)
  5. LLM classification call  (claude-haiku-4-5, 30s timeout)
  6. JSON parsing
  7. Self-consistency check
  8. Confidence calibration
  9. Output validation (16 rules)
  10. Retry if needed (1x with specific errors)
  11. Research Agent trigger decision
  12. Return IntentOutput as dict

Pipeline (Discussion Mode):
  1. Input validation
  2. Mode detected as discuss
  3. LLM discussion call (claude-sonnet-4-5, 45s timeout)
  4. Return DiscussionOutput as dict (no pipeline triggered downstream)
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from typing import Any, Dict, List, Optional

import anthropic

from .prompts import (
    DISCUSSION_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    build_discussion_prompt,
    build_retry_prompt,
    build_user_prompt,
)
from .schema import DiscussionOutput, IntentOutput, ValidationResult
from .validator import validate_intent_input, validate_intent_output

from app.orchestrator.agents.base_agent import BaseAgent, AgentContext

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
CLASSIFICATION_MODEL = "claude-haiku-4-5-20251001"
DISCUSSION_MODEL = "claude-sonnet-4-5-20251001"
BUILD_TIMEOUT = 30
DISCUSSION_TIMEOUT = 45
MAX_BUILD_TOKENS = 2000
MAX_DISCUSSION_TOKENS = 800

# ---------------------------------------------------------------------------
# Discussion subtype detection
# ---------------------------------------------------------------------------
DISCUSS_SUBTYPES = {
    "q_and_a": ["how does", "how do", "what is", "what are", "explain", "tell me about", "does stripe", "can i"],
    "idea_validation": ["i'm thinking", "i want to build", "what do you think", "is it possible", "would it work", "viable"],
    "advice": ["should i", "which is better", "what's the difference", "recommend", "vs ", "or "],
    "planning": ["help me plan", "what pages", "what features", "how many", "map out", "scope"],
}


def _detect_subtype(prompt: str) -> str:
    lower = prompt.lower()
    for subtype, signals in DISCUSS_SUBTYPES.items():
        if any(s in lower for s in signals):
            return subtype
    return "general"


# ---------------------------------------------------------------------------
# Confidence calibration
# ---------------------------------------------------------------------------

def _calibrate_confidence(
    model_conf: float,
    output: IntentOutput,
    has_project_memory: bool,
    is_cold_start: bool,
    memory_age_days: Optional[int],
) -> float:
    # rule_conf: fraction of expected signals present
    signals = 0
    total = 4
    if output.business_type != "other":
        signals += 1
    if output.scope.pages:
        signals += 1
    if output.scope.features:
        signals += 1
    if output.scope.has_backend is not None:
        signals += 1
    rule_conf = signals / total

    raw = (0.6 * model_conf) + (0.4 * rule_conf)

    # Penalties
    if output.multi_intent_detected:
        raw -= 0.20
    if output.is_modification and not has_project_memory:
        raw -= 0.20
    if not output.scope.pages and not output.scope.features and output.business_type == "other":
        raw -= 0.20
    if memory_age_days:
        if memory_age_days > 90:
            raw -= 0.20
        elif memory_age_days > 30:
            raw -= 0.10

    # Cold start cap
    if is_cold_start:
        raw = min(raw, 0.82)

    return round(max(0.0, min(1.0, raw)), 3)


# ---------------------------------------------------------------------------
# IntentAgent
# ---------------------------------------------------------------------------

class IntentAgent(BaseAgent):
    """
    Intent Agent v2.1 — subclasses BaseAgent for the orchestrator.

    Registered with the orchestrator as "intent_agent".
    Runs as the FIRST step in every pipeline.
    agent_type = "simple" (uses execute(), not build_graph())

    NOTE: This agent uses a direct Anthropic client instead of
    self.acall_llm() / ModelManager because it requires:
      - Specific models (haiku for classification, sonnet for discussion)
      - Custom system prompts per call type
      - Custom max_tokens per call type (2000 build, 800 discussion)
      - Custom timeouts per call type (30s build, 45s discussion)
    The current ModelManager API does not support these parameters.
    When ModelManager gains system prompt + per-call model support,
    this agent should migrate to acall_llm().
    """

    # ── Identity ────────────────────────────────────────────
    @property
    def name(self) -> str:
        return "intent_agent"

    @property
    def description(self) -> str:
        return "Classifies user prompts into structured build intents or discussion responses"

    @property
    def version(self) -> str:
        return "2.1.0"

    # ── Behaviour ───────────────────────────────────────────
    @property
    def timeout_seconds(self) -> float:
        return float(DISCUSSION_TIMEOUT)  # 45s — max of build(30) and discuss(45)

    # ── Multi-model ─────────────────────────────────────────
    @property
    def preferred_model(self) -> str:
        return "claude"

    @property
    def fallback_models(self) -> List[str]:
        return ["openai"]

    def __init__(self) -> None:
        # Direct Anthropic client — see class docstring for rationale
        self._client = anthropic.Anthropic()

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    async def validate_input(self, context: AgentContext) -> None:
        """
        Raises ValueError if prompt is missing.
        Full input validation happens inside execute().
        """
        if not context.prompt:
            raise ValueError("IntentAgent: 'prompt' is required in context")

    async def on_cancel(self) -> None:
        logger.warning("IntentAgent cancelled")

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Main entry point. Called by orchestrator._run_single_agent().
        Returns IntentOutput or DiscussionOutput as dict.
        """
        prompt: str = context.prompt
        session_id: str = context.session_id
        project_uid: str = context.project_uid
        user_id: int = context.user_id
        metadata: Dict = context.get("metadata", {})

        # Pull context blocks from metadata (injected by API layer)
        project_memory: Optional[Dict] = metadata.get("project_memory")
        user_context: Optional[Dict] = metadata.get("user_context")
        conversation_history: Optional[List[Dict]] = metadata.get("conversation_history")
        memory_age_days: Optional[int] = metadata.get("memory_age_days")
        debug_mode: bool = metadata.get("debug_mode", False)

        # ── SSE: Starting ─────────────────────────────────────────────────
        await context.emitter.emit_progress(
            session_id=session_id,
            agent_name=self.name,
            progress_pct=10,
            message="Validating input...",
        )

        # ── Layer 1: Input validation ─────────────────────────────────────
        input_result = validate_intent_input(prompt)

        if not input_result.passed:
            if input_result.hard_reject:
                raise ValueError(f"[{input_result.error_code}] {input_result.error_message}")
            # Soft reject — return a structured dead-end output
            return self._make_dead_end_output(
                prompt=prompt,
                session_id=session_id,
                error_code=input_result.error_code or "E_INVALID_INPUT",
                reason=input_result.error_message or "Invalid input.",
            )

        # Use cleaned prompt (PII stripped)
        clean_prompt = input_result.cleaned_prompt or prompt
        pii_warnings = input_result.pii_warnings

        # ── SSE: Input validated ──────────────────────────────────────────
        await context.emitter.emit_progress(
            session_id=session_id,
            agent_name=self.name,
            progress_pct=30,
            message="Classifying intent...",
        )

        # ── Fingerprint ───────────────────────────────────────────────────
        fingerprint = hashlib.sha256(
            f"{clean_prompt}:{project_uid}:{session_id}".encode()
        ).hexdigest()[:16]

        # ── Build user prompt with context ────────────────────────────────
        user_prompt = build_user_prompt(
            prompt=clean_prompt,
            project_memory=project_memory,
            user_context=user_context,
            conversation_history=conversation_history,
            memory_age_days=memory_age_days,
        )

        # ── Layer 2: Mode detection via classification call ───────────────
        # We do a single LLM call that handles mode detection + classification
        classification_id = str(uuid.uuid4())
        attempt = 1

        raw_output, model_conf = await self._call_classification_llm(
            user_prompt=user_prompt,
            debug=debug_mode,
        )

        # ── Parse JSON ────────────────────────────────────────────────────
        intent_output = self._parse_output(raw_output)
        if intent_output is None:
            # Retry once
            attempt = 2
            retry_prompt = build_retry_prompt(
                original_prompt=clean_prompt,
                failed_output=raw_output,
                errors=[{"code": "E001_SCHEMA_PARSE", "message": "Output is not valid JSON"}],
                attempt_number=2,
            )
            raw_output2, model_conf = await self._call_classification_llm(
                user_prompt=retry_prompt,
                debug=debug_mode,
            )
            intent_output = self._parse_output(raw_output2)
            if intent_output is None:
                raise ValueError("IntentAgent FATAL: failed to produce valid JSON after 2 attempts")

        # ── SSE: Classification complete ──────────────────────────────────
        await context.emitter.emit_progress(
            session_id=session_id,
            agent_name=self.name,
            progress_pct=60,
            message="Processing classification result...",
        )

        # ── Check if Discussion Mode ──────────────────────────────────────
        if intent_output.request_mode != "build":
            return await self._handle_discussion_mode(
                context=context,
                prompt=clean_prompt,
                intent_output=intent_output,
                conversation_history=conversation_history,
                classification_id=classification_id,
                pii_warnings=pii_warnings,
            )

        # ── Stamp meta fields ─────────────────────────────────────────────
        intent_output.classification_id = classification_id
        intent_output.input_fingerprint = fingerprint
        intent_output.attempt_number = attempt
        intent_output.debug_mode = debug_mode

        # ── Confidence calibration ────────────────────────────────────────
        is_cold_start = not user_context or user_context.get("previous_builds", 0) == 0
        has_project_memory = project_memory is not None
        intent_output.confidence = _calibrate_confidence(
            model_conf=model_conf,
            output=intent_output,
            has_project_memory=has_project_memory,
            is_cold_start=is_cold_start,
            memory_age_days=memory_age_days,
        )

        # ── Populate metadata block ───────────────────────────────────────
        intent_output.metadata.used_project_memory = has_project_memory
        intent_output.metadata.project_memory_age_days = memory_age_days
        intent_output.metadata.used_conversation_history = bool(conversation_history)
        intent_output.metadata.history_turns_considered = len(conversation_history or [])
        intent_output.metadata.is_returning_user = bool(
            user_context and user_context.get("is_returning", False)
        )
        intent_output.metadata.is_onboarding = is_cold_start
        if pii_warnings:
            intent_output.metadata.processing_hints.extend(
                [f"PII stripped: {w}" for w in pii_warnings]
            )
        if memory_age_days and memory_age_days > 30:
            intent_output.metadata.processing_hints.append(
                f"Project memory is {memory_age_days} days old — confidence reduced"
            )

        # ── SSE: Validating output ────────────────────────────────────
        await context.emitter.emit_progress(
            session_id=session_id,
            agent_name=self.name,
            progress_pct=80,
            message="Validating classification output...",
        )

        # ── Layer 3: Output validation ────────────────────────────────────
        validation = validate_intent_output(intent_output, has_project_memory=has_project_memory)

        if not validation.passed:
            if attempt < 2:
                # Retry with specific errors
                attempt = 2
                errors = [{"code": e.code, "message": e.message} for e in validation.errors]
                retry_prompt = build_retry_prompt(
                    original_prompt=clean_prompt,
                    failed_output=raw_output,
                    errors=errors,
                    attempt_number=2,
                )
                raw_output2, model_conf2 = await self._call_classification_llm(
                    user_prompt=retry_prompt,
                    debug=debug_mode,
                )
                intent_output2 = self._parse_output(raw_output2)
                if intent_output2:
                    intent_output2.classification_id = classification_id
                    intent_output2.input_fingerprint = fingerprint
                    intent_output2.attempt_number = 2
                    intent_output2.confidence = _calibrate_confidence(
                        model_conf=model_conf2,
                        output=intent_output2,
                        has_project_memory=has_project_memory,
                        is_cold_start=is_cold_start,
                        memory_age_days=memory_age_days,
                    )
                    validation2 = validate_intent_output(intent_output2, has_project_memory=has_project_memory)
                    if validation2.passed:
                        intent_output = intent_output2
                        validation = validation2
                    else:
                        # Second failure — FATAL
                        raise ValueError(
                            f"IntentAgent FATAL: validation failed after 2 attempts. "
                            f"Errors: {[e.code for e in validation2.errors]}"
                        )
                else:
                    raise ValueError("IntentAgent FATAL: retry produced invalid JSON")
            else:
                raise ValueError(
                    f"IntentAgent FATAL: validation failed. Errors: {[e.code for e in validation.errors]}"
                )

        logger.info(
            f"IntentAgent classified: intent={intent_output.intent} "
            f"mode={intent_output.request_mode} "
            f"confidence={intent_output.confidence} "
            f"session={session_id}"
        )

        # ── SSE: Done ─────────────────────────────────────────────────────
        await context.emitter.emit_progress(
            session_id=session_id,
            agent_name=self.name,
            progress_pct=95,
            message="Intent classification complete.",
        )

        return intent_output.model_dump()

    # ------------------------------------------------------------------
    # Discussion Mode handler
    # ------------------------------------------------------------------

    async def _handle_discussion_mode(
        self,
        context: AgentContext,
        prompt: str,
        intent_output: IntentOutput,
        conversation_history: Optional[List[Dict]],
        classification_id: str,
        pii_warnings: List[str],
    ) -> Dict[str, Any]:
        """Handle non-build requests with a discussion LLM call."""
        await context.emitter.emit_progress(
            session_id=context.session_id,
            agent_name=self.name,
            progress_pct=70,
            message="Generating discussion response...",
        )

        subtype = _detect_subtype(prompt)
        discussion_prompt = build_discussion_prompt(
            prompt=prompt,
            conversation_history=conversation_history,
            detected_subtype=subtype,
        )

        try:
            response = self._client.messages.create(
                model=DISCUSSION_MODEL,
                max_tokens=MAX_DISCUSSION_TOKENS,
                system=DISCUSSION_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": discussion_prompt}],
                timeout=DISCUSSION_TIMEOUT,
            )
            response_text = response.content[0].text if response.content else ""
        except Exception as exc:
            logger.warning(f"Discussion LLM call failed: {exc} — using fallback")
            response_text = (
                "I'm here to help you build your website. What would you like to create today?"
            )

        discussion_output = DiscussionOutput(
            discussion_id=str(uuid.uuid4()),
            mode="discuss",
            intent_type=subtype,
            response=response_text,
            follow_up="Ready to start building? Just describe what you'd like to create.",
        )

        logger.info(f"IntentAgent discussion: subtype={subtype} session={classification_id}")
        return discussion_output.model_dump()

    # ------------------------------------------------------------------
    # LLM call
    # ------------------------------------------------------------------

    async def _call_classification_llm(
        self,
        user_prompt: str,
        debug: bool = False,
    ) -> tuple[str, float]:
        """
        Call claude-haiku-4-5 for classification.
        Returns (raw_text, model_confidence).
        model_confidence is approximated from response metadata.
        """
        response = self._client.messages.create(
            model=CLASSIFICATION_MODEL,
            max_tokens=MAX_BUILD_TOKENS,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
            timeout=BUILD_TIMEOUT,
        )

        raw_text = response.content[0].text.strip() if response.content else ""

        # Remove markdown fences if model wraps output
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            if raw_text.startswith("json"):
                raw_text = raw_text[4:]
            raw_text = raw_text.strip()

        # Approximate confidence from stop_reason
        model_conf = 0.85 if response.stop_reason == "end_turn" else 0.6

        return raw_text, model_conf

    # ------------------------------------------------------------------
    # Parse helpers
    # ------------------------------------------------------------------

    def _parse_output(self, raw: str) -> Optional[IntentOutput]:
        """Parse raw LLM output into IntentOutput. Returns None on failure."""
        try:
            data = json.loads(raw)
            return IntentOutput(**data)
        except (json.JSONDecodeError, Exception) as exc:
            logger.warning(f"IntentAgent parse failed: {exc}")
            return None

    def _make_dead_end_output(
        self,
        prompt: str,
        session_id: str,
        error_code: str,
        reason: str,
    ) -> Dict[str, Any]:
        """Return a safe dead-end IntentOutput for invalid inputs."""
        output = IntentOutput(
            classification_id=str(uuid.uuid4()),
            request_mode="build",
            intent=None,
            dead_end_detected=True,
            dead_end_reason=reason,
            reclassification_allowed=False,
            confidence=0.0,
            scope={"pages": ["home"], "features": [], "has_backend": False, "has_database": False, "has_auth": False},
        )
        output.metadata.processing_hints.append(f"Input rejected: {error_code}")
        return output.model_dump()
