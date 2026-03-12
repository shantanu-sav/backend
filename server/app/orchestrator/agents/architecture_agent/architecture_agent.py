"""
Architecture Agent  (v2.0)
========================================

The single highest-leverage node in the Savannah pipeline.
Produces a strict JSON *executable blueprint* — architecture, visual
identity, API contracts, DB schema, content briefs, subtask assignments —
consumed by every downstream agent.  **It never writes code.**

Execution flow:
    prepare_context → generate_blueprint (+ retry) → validate_and_score → return

Implements every section of ARCHITECTURE_AGENT_IMPLEMENTATION_PLAN.md:
    §1  Agent identity & registration
    §2  End-to-end execution flow
    §3  Project memory
    §5  Modification requests (delta mode)
    §6  Schema & guardrail validation (3-layer)
    §7  Error handling & retries
    §8  HITL interrupts
    §9  Quality scoring & observability
    §10 Downstream handoff
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from . import config

from langgraph.errors import GraphInterrupt
from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ..utils import extract_intent_and_routing
from .prompts import SYSTEM_PROMPT, USER_TEMPLATE, RETRY_TEMPLATE
from .validators import validate_blueprint, ValidationResult
from .quality_scorer import score_blueprint, QualityScore
from app.orchestrator.schemas.agents.architecture_schemas import (
    BlueprintOutput,
    DOWNSTREAM_PRUNING_MAP,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_MEMORY_TOKENS_APPROX = 1000   # ~1K token budget for project memory
_MAX_MEMORY_SESSIONS = 3
_MAX_MEMORY_FILE_PATHS = 50


# ---------------------------------------------------------------------------
# Architecture Agent
# ---------------------------------------------------------------------------

class ArchitectureAgent(BaseAgent):
    """
    Produces a strict JSON executable blueprint for downstream agents.

    Identity (per §1):
        name:            "architecture"
        agent_type:      SINGLE_PASS
        model:           claude-sonnet-4-5
        timeout:         {config.TIMEOUT} s
        failure mode:    FATAL — pipeline aborts
    """

    # ── §1 Agent Identity ────────────────────────────────────────────────

    @property
    def name(self) -> str:
        return "architecture"

    @property
    def description(self) -> str:
        return (
            "Produces a strict JSON executable blueprint — architecture, "
            "visual identity, API contracts, DB schema, content briefs, "
            "and subtask assignments — consumed by every downstream agent."
        )

    @property
    def version(self) -> str:
        return "2.0.0"

    @property
    def agent_type(self) -> AgentType:
        return AgentType.SINGLE_PASS

    @property
    def timeout_seconds(self) -> float:
        return config.TIMEOUT

    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "openai", "model_name": "gpt-4o"},
        ]

    # ── §2 execute — direct LLM call ────────────────────────────────

    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Execute the Architecture Agent:

            prepare_context → generate_blueprint (+ retry) → score_and_finalize → return dict
        """
        # Step 1: Prepare context from upstream pipeline state
        prep = await self._prepare_context(context)

        # Step 2: Generate blueprint via LLM (with retry on validation failure)
        blueprint_dict, validation, attempt, model_used, llm_duration_ms, hitl_triggered = (
            await self._generate_blueprint(context, prep)
        )

        # Step 3: Score quality, attach handoff metadata, build observability
        return self._score_and_finalize(
            prep, blueprint_dict, validation, attempt,
            model_used, llm_duration_ms, hitl_triggered,
        )

    # ── §3, §5 — Prepare Context ────────────────────────────────────────

    async def _prepare_context(self, context: AgentContext) -> Dict[str, Any]:
        """Extract intent, routing, project memory, and delta-mode file paths."""
        state = {
            "prompt": context.prompt,
            "session_id": context.session_id,
            "project_uid": context.project_uid,
            "user_id": context.user_id,
            "agent_outputs": context.get("agent_outputs", {}),
            "metadata": context.get("metadata", {}),
        }

        intent, routing = extract_intent_and_routing(state)
        is_mod = intent.get("is_modification", False)

        project_memory = self._prune_project_memory(
            state.get("metadata", {}).get("project_memory", {})
        )

        existing_file_paths: list[str] = []
        if is_mod:
            existing_bp = state.get("agent_outputs", {}).get("architecture", {}).get("blueprint", {})
            existing_file_paths = [f.get("path", "") for f in existing_bp.get("file_tree", [])]

        return {
            "state": state,
            "intent": intent,
            "routing": routing,
            "is_mod": is_mod,
            "project_memory": project_memory,
            "existing_file_paths": existing_file_paths,
        }

    # ── §2, §7, §8 — Generate Blueprint ─────────────────────────────────

    async def _generate_blueprint(
        self, context: AgentContext, prep: Dict[str, Any],
    ) -> Tuple[dict, ValidationResult, int, str, float, bool]:
        """
        Call LLM, validate, retry once on failure.

        Returns:
            (blueprint_dict, validation, attempt, model_used, llm_duration_ms, hitl_triggered)
        """
        state = prep["state"]
        intent = prep["intent"]
        routing = prep["routing"]
        is_mod = prep["is_mod"]
        project_memory = prep["project_memory"]
        existing_file_paths = prep["existing_file_paths"]

        # §8 — HITL interrupts
        hitl_triggered = await self._maybe_hitl_interrupt(intent, project_memory, context)

        # Build prompt
        full_prompt = self._build_prompt(state, intent, routing, project_memory)

        # §7 — LLM call (attempt 1)
        content, model_used, llm_meta, llm_duration_ms = await self._call_llm_timed(context, full_prompt, attempt=1)

        # §6 — 3-layer validation
        validation = validate_blueprint(
            raw_output=content, intent=intent,
            existing_file_paths=existing_file_paths if is_mod else None,
            is_delta=is_mod,
        )

        if validation.passed and validation.blueprint:
            return validation.blueprint.model_dump(), validation, 1, model_used, llm_duration_ms, hitl_triggered

        # §7 — Retry once (attempt 2)
        logger.warning(f"[architecture] Validation failed (attempt 1), retrying. Errors: {validation.error_summary}")

        retry_prompt = f"{SYSTEM_PROMPT}\n\n{RETRY_TEMPLATE.format(validation_errors=validation.error_summary, original_prompt=state.get('prompt', ''))}"
        content, model_used, llm_meta, llm_duration_ms = await self._call_llm_timed(context, retry_prompt, attempt=2)

        validation = validate_blueprint(
            raw_output=content, intent=intent,
            existing_file_paths=existing_file_paths if is_mod else None,
            is_delta=is_mod,
        )

        if validation.passed and validation.blueprint:
            return validation.blueprint.model_dump(), validation, 2, model_used, llm_duration_ms, hitl_triggered

        error_msg = f"ARCHITECTURE_SCHEMA_INVALID: Validation failed after retry.\n{validation.error_summary}"
        logger.error(f"[architecture] {error_msg}")
        raise RuntimeError(error_msg)

    # ── §9, §10 — Score & Finalize ───────────────────────────────────────

    def _score_and_finalize(
        self,
        prep: Dict[str, Any],
        bp_dict: dict,
        validation: ValidationResult,
        attempt: int,
        model_used: str,
        llm_duration_ms: float,
        hitl_triggered: bool,
    ) -> Dict[str, Any]:
        """Quality scoring, observability, and downstream handoff."""
        intent = prep["intent"]

        # §9 — Quality scoring (non-blocking)
        try:
            bp = BlueprintOutput.model_validate(bp_dict)
            quality_dict = score_blueprint(bp, intent).to_dict()
        except Exception as e:
            logger.warning(f"[architecture] Quality scoring failed (non-blocking): {e}")
            quality_dict = {"total": 0, "grade": "N/A", "error": str(e)}

        # §10 — Downstream handoff metadata
        bp_dict["_pruning_map"] = DOWNSTREAM_PRUNING_MAP

        # §9 — Observability
        observability = self._build_observability(
            prep["state"], intent, attempt,
            model_used=model_used or "anthropic",
            duration_ms=llm_duration_ms,
            status="success" if attempt == 1 else "retry_success",
            blueprint=bp_dict,
            hitl_triggered=hitl_triggered,
        )
        observability["quality_score"] = quality_dict.get("total", 0)
        observability["quality_grade"] = quality_dict.get("grade", "N/A")

        logger.info(
            f"[architecture] Blueprint complete: quality={quality_dict.get('total', 0)}/100 "
            f"({quality_dict.get('grade', 'N/A')}) "
            f"files={len(bp_dict.get('file_tree', []))} "
            f"subtasks={len(bp_dict.get('subtasks', []))} "
            f"api_endpoints={len(bp_dict.get('api_contract', []) or [])}"
        )

        return {
            "blueprint": bp_dict,
            "quality_score": quality_dict,
            "observability": observability,
            "validation_result": {"passed": True, "warnings": [
                {"code": w.code, "message": w.message, "field": w.field}
                for w in validation.warnings
            ]},
        }

    # ── Private helpers ──────────────────────────────────────────────────

    def _build_prompt(
        self, state: dict, intent: dict, routing: dict, project_memory: dict,
    ) -> str:
        """Assemble the full system + user prompt for the LLM."""
        intent_json = json.dumps(intent, indent=2, default=str)
        routing_json = json.dumps(routing, indent=2, default=str) if routing else "No routing context."
        memory_json = json.dumps(project_memory, indent=2, default=str) if project_memory else "None"

        # Extract focus block fields from intent & routing
        scope = intent.get("scope", {})
        negative = intent.get("negative_constraints")
        gaps = intent.get("capability_gaps")
        compliance = intent.get("compliance_flags")

        # dev_mode from top-level metadata (controls backend file injection)
        dev_mode = state.get("metadata", {}).get("dev_mode", False)

        user_msg = USER_TEMPLATE.format(
            user_message=state.get("prompt", ""),
            intent_json=intent_json,
            routing_json=routing_json,
            project_memory=memory_json,
            similarity_matches="No similar projects found.",
            routing_mode=routing.get("mode", "build") if routing else "build",
            complexity=intent.get("project_complexity", "standard"),
            has_backend=scope.get("has_backend", False),
            has_database=scope.get("has_database", False),
            has_auth=scope.get("has_auth", False),
            dev_mode=dev_mode,
            business_type_raw=intent.get("business_type_raw", intent.get("business_type", "unknown")),
            negative_constraints_summary=", ".join(negative) if negative else "none",
            capability_gaps_summary=", ".join(gaps) if gaps else "none",
            compliance_flags_summary=", ".join(compliance) if compliance else "none",
        )
        return f"{SYSTEM_PROMPT}\n\n{user_msg}"

    async def _call_llm_timed(
        self, context: AgentContext, prompt: str, *, attempt: int,
    ) -> Tuple[str, str, Optional[dict], float]:
        """Call LLM and return (content, model_used, llm_meta, duration_ms)."""
        started = time.time()
        try:
            content, model_used, llm_meta = await self.acall_llm(context, prompt)
        except Exception as e:
            suffix = "" if attempt == 1 else " Retry failed:"
            error_msg = f"ARCHITECTURE_MODEL_ERROR:{suffix} {type(e).__name__}: {e}"
            logger.error(f"[architecture] LLM call failed (attempt {attempt}): {error_msg}")
            raise RuntimeError(error_msg) from e
        duration_ms = round((time.time() - started) * 1000, 2)
        return content, model_used, llm_meta, duration_ms

    @staticmethod
    def _prune_project_memory(memory: dict) -> dict:
        """§3 — Prune project memory to ~1K token budget."""
        if not memory:
            return {}

        pruned: Dict[str, Any] = {}
        for key in ("architecture_decisions", "tech_stack", "style_preferences", "known_issues"):
            if key in memory:
                pruned[key] = memory[key]

        sessions = memory.get("session_history", [])
        if sessions:
            pruned["session_history"] = sessions[-_MAX_MEMORY_SESSIONS:]

        file_tree = memory.get("file_tree_snapshot", [])
        if file_tree:
            pruned["file_tree_snapshot"] = file_tree[:_MAX_MEMORY_FILE_PATHS]

        return pruned

    @staticmethod
    async def _maybe_hitl_interrupt(
        intent: dict, project_memory: dict, context: AgentContext,
    ) -> bool:
        """§8 — Ask clarifying questions. Color scheme always fires; others only for complex first-time builds."""
        ask_human = context.ask_human
        triggered = False

        # Color scheme — always ask, regardless of complexity or memory
        try:
            response = await ask_human.choose(
                "Color scheme preference?",
                options=["Light mode", "Dark mode", "Auto (system preference)"],
                default="Light mode",
                description="Sets the base palette direction.",
            )
            if response and hasattr(response, "value"):
                intent["color_preferences"] = response.value
            elif isinstance(response, str):
                intent["color_preferences"] = response
            triggered = True
        except GraphInterrupt:
            raise
        except Exception as e:
            logger.warning(f"[architecture] HITL color question failed (using default): {e}")
            intent["color_preferences"] = "Light mode"

        # Remaining questions only for complex first-time builds
        if intent.get("project_complexity", "simple") == "simple":
            return triggered
        if project_memory:
            return triggered
        if intent.get("is_modification") or intent.get("is_bug_fix"):
            return triggered
        if intent.get("metadata", {}).get("is_returning_user", False):
            return triggered
        if intent.get("dead_end_detected", False):
            return triggered

        # Vibe / tone
        if not intent.get("tone") and not intent.get("target_audience"):
            try:
                response = await ask_human.choose(
                    "What's the vibe for your site?",
                    options=["Warm & inviting", "Bold & energetic", "Clean & professional",
                             "Playful & creative", "Luxurious & premium"],
                    default="Warm & inviting",
                    description="This helps me choose the right colors, fonts, and overall feel.",
                )
                if response and hasattr(response, "value"):
                    intent["tone"] = response.value
                elif isinstance(response, str):
                    intent["tone"] = response
                triggered = True
            except GraphInterrupt:
                raise
            except Exception as e:
                logger.warning(f"[architecture] HITL vibe question failed (using default): {e}")
                intent["tone"] = "Warm & inviting"

        # Payment integration
        btype = intent.get("business_type", "")
        third_party = intent.get("third_party_hints", {})
        confirmed = third_party.get("confirmed", []) if isinstance(third_party, dict) else []
        has_payment = any(p in str(confirmed).lower() for p in ["stripe", "paypal", "square", "payment"])

        if btype in ("ecommerce", "saas", "marketplace") and not has_payment:
            try:
                response = await ask_human.choose(
                    "How should customers pay?",
                    options=["Stripe checkout", "PayPal", "Square", "Multiple options"],
                    default="Stripe checkout",
                    description="I'll set up the payment integration in the blueprint.",
                )
                if response and hasattr(response, "value") and isinstance(third_party, dict):
                    third_party.setdefault("confirmed", []).append(response.value)
                triggered = True
            except GraphInterrupt:
                raise
            except Exception as e:
                logger.warning(f"[architecture] HITL payment question failed (using default): {e}")
                if isinstance(third_party, dict):
                    third_party.setdefault("confirmed", []).append("Stripe checkout")

        return triggered

    @staticmethod
    def _build_observability(
        state: dict,
        intent: dict,
        attempt: int,
        *,
        model_used: str = "",
        duration_ms: float = 0,
        status: str = "success",
        error: str = "",
        blueprint: dict | None = None,
        llm_meta: dict | None = None,
        validation_errors: str = "",
        hitl_triggered: bool = False,
    ) -> dict:
        """§9 — Build the structured observability payload."""
        meta = llm_meta or {}

        obs: Dict[str, Any] = {
            "agent": "architecture",
            "session_id": state.get("session_id", ""),
            "attempt": attempt,
            "model": model_used,
            "duration_ms": duration_ms,
            "tool_calls": [],
            "input_tokens": meta.get("input_tokens", 0),
            "output_tokens": meta.get("output_tokens", 0),
            "cost_usd": meta.get("cost_usd", 0),
            "status": status,
            "complexity": intent.get("project_complexity", "unknown"),
            "task_complexity": intent.get("task_complexity", "unknown"),
            "business_type": intent.get("business_type", "unknown"),
            "business_type_raw": intent.get("business_type_raw", "unknown"),
            "brand_maturity": intent.get("brand_maturity", "unknown"),
            "content_scale": intent.get("content_scale", "unknown"),
            "is_modification": state.get("is_modification", False),
            "hitl_triggered": hitl_triggered,
            "validation_errors": validation_errors,
            "retry_count": max(0, attempt - 1),
            "confidence": intent.get("confidence", 0),
            "scope_completeness": intent.get("scope_completeness", "unknown"),
            "capability_gaps": intent.get("capability_gaps", []),
            "needs_backend": intent.get("needs_backend", False),
            "needs_database": intent.get("needs_database", False),
            "intent_classification": intent.get("intent", "unknown"),
            "request_mode": intent.get("request_mode", "unknown"),
        }

        if blueprint:
            obs["file_count"] = len(blueprint.get("file_tree", []))
            obs["subtask_count"] = len(blueprint.get("subtasks", []))
            obs["api_endpoint_count"] = len(blueprint.get("api_contract", []) or [])
            obs["db_table_count"] = len(
                (blueprint.get("db_schema_sketch") or {}).get("tables", [])
            )

        if error:
            obs["error"] = error

        return obs

    # ── Lifecycle overrides ──────────────────────────────────────────────

    async def validate_input(self, context: AgentContext) -> None:
        """Pre-flight: ensure intent_agent output is present in upstream results."""
        intent_output = context.get_agent_output("intent_agent")
        if not intent_output:
            logger.warning(
                "[architecture] No intent_agent output found in agent_outputs — "
                "will proceed with empty intent"
            )

    async def on_cancel(self) -> None:
        logger.info("[architecture] Cancelled")
