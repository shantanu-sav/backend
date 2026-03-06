"""
Architecture Agent  (v2.0 — LangGraph)
========================================

The single highest-leverage node in the Savannah pipeline.
Produces a strict JSON *executable blueprint* — architecture, visual
identity, API contracts, DB schema, content briefs, subtask assignments —
consumed by every downstream agent.  **It never writes code.**

LangGraph sub-graph:
    __start__ → prepare_context → generate_blueprint → validate_and_score → END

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
from typing_extensions import TypedDict

from langgraph.graph import StateGraph, END

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from .prompts import SYSTEM_PROMPT, USER_TEMPLATE, RETRY_TEMPLATE
from .validators import validate_blueprint, ValidationResult
from .quality_scorer import score_blueprint, QualityScore
from app.orchestrator.schemas.agents.architecture_schemas import (
    BlueprintOutput,
    DOWNSTREAM_PRUNING_MAP,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Internal graph state
# ---------------------------------------------------------------------------

class ArchitectureState(TypedDict, total=False):
    """State flowing through the Architecture Agent's internal sub-graph."""
    # Carried from pipeline
    prompt: str
    session_id: str
    project_uid: str
    user_id: int
    agent_outputs: dict
    metadata: dict

    # Architecture-specific
    intent: dict                        # Parsed IntentOutput from upstream
    routing: dict                       # Routing context from intent wrapper
    project_memory: dict                # Structured recall for returning users
    raw_llm_output: str                 # Raw blueprint JSON string from LLM
    validation_result: dict             # Serialised ValidationResult
    blueprint: dict                     # Validated BlueprintOutput (dict form)
    quality_score: dict                 # QualityScore dict
    observability: dict                 # Full observability payload
    is_modification: bool               # Delta mode flag
    existing_file_paths: list           # For delta guard
    attempt: int                        # 1 or 2 (retry)
    error: str                          # Non-empty on failure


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
        timeout:         45 s
        failure mode:    FATAL — pipeline aborts
    """

    # ── §1 Agent Identity ────────────────────────────────────────────────

    @property
    def name(self) -> str:
        return "architecture_agent"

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
        return 1800.0

    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}

    @property
    def fallback_llms(self) -> list[LLMConfig]:
        return [
            {"llm_type": "openai", "model_name": "gpt-4o"},
        ]

    # ── §2 build_graph — 3-node sub-graph ────────────────────────────────

    def build_graph(self, context: AgentContext):
        """
        Build the Architecture Agent's internal LangGraph:

            __start__ → prepare_context
                      → generate_blueprint
                      → validate_and_score
                      → END
        """
        agent = self  # capture for closures

        # ── Node 1: Prepare Context (§3, §5) ────────────────────────────
        async def prepare_context(state: dict) -> dict:
            """Extract intent, routing, assemble project memory, and set up delta mode."""
            intent, routing = _extract_intent_and_routing(state)
            is_mod = intent.get("is_modification", False)

            # §3 — Project memory (prune to ~1K tokens)
            project_memory = _prune_project_memory(
                state.get("metadata", {}).get("project_memory", {})
            )

            # §5 — Delta mode: capture existing file paths for guard
            existing_file_paths: list[str] = []
            if is_mod:
                existing_bp = state.get("agent_outputs", {}).get("architecture", {}).get("blueprint", {})
                existing_file_paths = [f.get("path", "") for f in existing_bp.get("file_tree", [])]

            return {
                "intent": intent,
                "routing": routing,
                "project_memory": project_memory,
                "is_modification": is_mod,
                "existing_file_paths": existing_file_paths,
                "attempt": 1,
            }

        # ── Node 2: Generate Blueprint (§2, §5, §7, §8) ───────────────
        async def generate_blueprint(state: dict) -> dict:
            """Call LLM to produce the blueprint JSON, with retry on failure."""
            intent = state.get("intent", {})
            project_memory = state.get("project_memory", {})
            routing = state.get("routing", {})
            is_mod = state.get("is_modification", False)
            existing_file_paths = state.get("existing_file_paths", [])
            attempt = state.get("attempt", 1)

            # §8 — HITL interrupts (before generation for ambiguous inputs)
            hitl_triggered = False
            if attempt == 1:
                hitl_triggered = await _maybe_hitl_interrupt(state, intent, project_memory, context)

            # Build the user message
            intent_json = json.dumps(intent, indent=2, default=str)
            routing_json = json.dumps(routing, indent=2, default=str) if routing else "No routing context."
            memory_json = json.dumps(project_memory, indent=2, default=str) if project_memory else "None"

            user_msg = USER_TEMPLATE.format(
                user_message=state.get("prompt", ""),
                intent_json=intent_json,
                routing_json=routing_json,
                project_memory=memory_json,
                similarity_matches="No similar projects found.",
            )

            full_prompt = f"{SYSTEM_PROMPT}\n\n{user_msg}"

            # §7 — LLM call with error handling
            started = time.time()
            try:
                content, model_used, llm_meta = await agent.acall_llm(context, full_prompt)
            except Exception as e:
                error_msg = f"ARCHITECTURE_MODEL_ERROR: {type(e).__name__}: {e}"
                logger.error(f"[architecture] LLM call failed (attempt {attempt}): {error_msg}")
                return {
                    "raw_llm_output": "",
                    "error": error_msg,
                    "attempt": attempt,
                    "observability": _build_observability(
                        state, attempt, model_used="unknown",
                        duration_ms=round((time.time() - started) * 1000, 2),
                        status="failed", error=error_msg,
                        hitl_triggered=hitl_triggered,
                    ),
                }

            llm_duration_ms = round((time.time() - started) * 1000, 2)

            # §6 — 3-layer validation
            validation = validate_blueprint(
                raw_output=content,
                intent=intent,
                existing_file_paths=existing_file_paths if is_mod else None,
                is_delta=is_mod,
            )

            if validation.passed and validation.blueprint:
                # Success on this attempt
                bp_dict = validation.blueprint.model_dump()
                return {
                    "raw_llm_output": content,
                    "blueprint": bp_dict,
                    "validation_result": {"passed": True, "warnings": [
                        {"code": w.code, "message": w.message, "field": w.field}
                        for w in validation.warnings
                    ]},
                    "error": "",
                    "attempt": attempt,
                    "observability": _build_observability(
                        state, attempt,
                        model_used=model_used or "anthropic",
                        duration_ms=llm_duration_ms,
                        status="success",
                        blueprint=bp_dict,
                        llm_meta=llm_meta,
                        hitl_triggered=hitl_triggered,
                    ),
                }

            # §7 — Validation failed: retry once (attempt 2)
            if attempt >= 2:
                # Second failure → FATAL abort
                error_msg = f"ARCHITECTURE_SCHEMA_INVALID: Validation failed on attempt 2.\n{validation.error_summary}"
                logger.error(f"[architecture] {error_msg}")
                return {
                    "raw_llm_output": content,
                    "blueprint": {},
                    "validation_result": {"passed": False, "errors": validation.error_summary},
                    "error": error_msg,
                    "attempt": attempt,
                    "observability": _build_observability(
                        state, attempt,
                        model_used=model_used or "anthropic",
                        duration_ms=llm_duration_ms,
                        status="failed",
                        error=error_msg,
                        validation_errors=validation.error_summary,
                        hitl_triggered=hitl_triggered,
                    ),
                }

            # Attempt 1 failed → build retry prompt with error details
            logger.warning(
                f"[architecture] Validation failed (attempt {attempt}), retrying. "
                f"Errors: {validation.error_summary}"
            )

            retry_prompt = RETRY_TEMPLATE.format(
                validation_errors=validation.error_summary,
                original_prompt=state.get("prompt", ""),
            )
            retry_full = f"{SYSTEM_PROMPT}\n\n{retry_prompt}"

            # Retry LLM call
            retry_started = time.time()
            try:
                retry_content, retry_model, retry_meta = await agent.acall_llm(context, retry_full)
            except Exception as e:
                error_msg = f"ARCHITECTURE_MODEL_ERROR: Retry failed: {type(e).__name__}: {e}"
                logger.error(f"[architecture] {error_msg}")
                return {
                    "raw_llm_output": "",
                    "error": error_msg,
                    "attempt": 2,
                    "observability": _build_observability(
                        state, 2,
                        model_used="unknown",
                        duration_ms=round((time.time() - retry_started) * 1000, 2),
                        status="failed", error=error_msg,
                        hitl_triggered=hitl_triggered,
                    ),
                }

            retry_duration = round((time.time() - retry_started) * 1000, 2)

            # Re-validate retry output
            retry_validation = validate_blueprint(
                raw_output=retry_content,
                intent=intent,
                existing_file_paths=existing_file_paths if is_mod else None,
                is_delta=is_mod,
            )

            if retry_validation.passed and retry_validation.blueprint:
                bp_dict = retry_validation.blueprint.model_dump()
                return {
                    "raw_llm_output": retry_content,
                    "blueprint": bp_dict,
                    "validation_result": {"passed": True, "warnings": [
                        {"code": w.code, "message": w.message, "field": w.field}
                        for w in retry_validation.warnings
                    ]},
                    "error": "",
                    "attempt": 2,
                    "observability": _build_observability(
                        state, 2,
                        model_used=retry_model or "anthropic",
                        duration_ms=retry_duration,
                        status="retry_success",
                        blueprint=bp_dict,
                        llm_meta=retry_meta,
                        validation_errors=validation.error_summary,
                        hitl_triggered=hitl_triggered,
                    ),
                }

            # Retry also failed → FATAL
            error_msg = (
                f"ARCHITECTURE_SCHEMA_INVALID: Validation failed after retry.\n"
                f"{retry_validation.error_summary}"
            )
            logger.error(f"[architecture] {error_msg}")
            return {
                "raw_llm_output": retry_content,
                "blueprint": {},
                "validation_result": {"passed": False, "errors": retry_validation.error_summary},
                "error": error_msg,
                "attempt": 2,
                "observability": _build_observability(
                    state, 2,
                    model_used=retry_model or "anthropic",
                    duration_ms=retry_duration,
                    status="failed",
                    error=error_msg,
                    validation_errors=retry_validation.error_summary,
                    hitl_triggered=hitl_triggered,
                ),
            }

        # ── Node 3: Validate & Score (§6, §9, §10) ────────────────────
        async def validate_and_score(state: dict) -> dict:
            """Quality scoring + downstream handoff metadata."""
            blueprint_dict = state.get("blueprint", {})
            error = state.get("error", "")

            # If generation failed, propagate error
            if error or not blueprint_dict:
                # Raise to trigger pipeline abort (FATAL)
                if error:
                    raise RuntimeError(error)
                raise RuntimeError("ARCHITECTURE_SCHEMA_INVALID: No blueprint produced")

            # §9 — Quality scoring (non-blocking)
            try:
                bp = BlueprintOutput.model_validate(blueprint_dict)
                intent = state.get("intent", {})
                quality = score_blueprint(bp, intent)
                quality_dict = quality.to_dict()
            except Exception as e:
                logger.warning(f"[architecture] Quality scoring failed (non-blocking): {e}")
                quality_dict = {"total": 0, "grade": "N/A", "error": str(e)}

            # §9 — Merge quality into observability
            obs = state.get("observability", {})
            obs["quality_score"] = quality_dict.get("total", 0)
            obs["quality_grade"] = quality_dict.get("grade", "N/A")

            # §10 — Downstream handoff metadata
            blueprint_dict["_pruning_map"] = DOWNSTREAM_PRUNING_MAP

            # Log observability payload
            logger.info(
                f"[architecture] Blueprint complete: quality={quality_dict.get('total', 0)}/100 "
                f"({quality_dict.get('grade', 'N/A')}) "
                f"files={len(blueprint_dict.get('file_tree', []))} "
                f"subtasks={len(blueprint_dict.get('subtasks', []))} "
                f"api_endpoints={len(blueprint_dict.get('api_contract', []) or [])}"
            )

            return {
                "blueprint": blueprint_dict,
                "quality_score": quality_dict,
                "observability": obs,
            }

        # ── Build & compile the sub-graph ──────────────────────────────
        workflow = StateGraph(ArchitectureState)
        workflow.add_node("prepare_context", prepare_context)
        workflow.add_node("generate_blueprint", generate_blueprint)
        workflow.add_node("validate_and_score", validate_and_score)

        workflow.set_entry_point("prepare_context")
        workflow.add_edge("prepare_context", "generate_blueprint")
        workflow.add_edge("generate_blueprint", "validate_and_score")
        workflow.add_edge("validate_and_score", END)

        return workflow.compile()

    # ── Lifecycle overrides ──────────────────────────────────────────────

    async def validate_input(self, context: AgentContext) -> None:
        """
        Pre-flight: ensure intent_agent output is present in upstream results.
        """
        intent_output = context.get_agent_output("intent_agent")
        if not intent_output:
            logger.warning(
                "[architecture] No intent_agent output found in agent_outputs — "
                "will proceed with empty intent"
            )

    async def on_cancel(self) -> None:
        logger.info("[architecture] Cancelled")


# ---------------------------------------------------------------------------
# Helper functions (module-level for testability)
# ---------------------------------------------------------------------------

def _extract_intent_and_routing(state: dict) -> tuple[dict, dict]:
    """
    Extract intent and routing from upstream agent output or state metadata.

    Handles both the new wrapped format (v2.1):
        { success, session_id, duration_ms, intent_output: {...}, routing: {...} }
    and the legacy flat format where the intent dict is stored directly.
    """
    raw = state.get("agent_outputs", {}).get("intent_agent", {})

    if raw:
        # New wrapped format: has 'intent_output' key
        if "intent_output" in raw:
            intent = raw.get("intent_output", {})
            routing = raw.get("routing", {})
            return intent, routing
        # Legacy flat format: the dict IS the intent
        return raw, {}

    # Fallback: maybe stored in metadata
    meta_intent = state.get("metadata", {}).get("intent", {})
    if isinstance(meta_intent, dict) and "intent_output" in meta_intent:
        return meta_intent.get("intent_output", {}), meta_intent.get("routing", {})
    return meta_intent, state.get("metadata", {}).get("routing", {})


def _prune_project_memory(memory: dict) -> dict:
    """
    §3 — Prune project memory to ~1K token budget.

    Keeps:
        - architecture_decisions (all)
        - tech_stack (all)
        - style_preferences (all)
        - session_history (last 3)
        - known_issues (all)
        - file_tree_snapshot (first 50 paths)
    """
    if not memory:
        return {}

    pruned: Dict[str, Any] = {}

    # Always keep these fully
    for key in ("architecture_decisions", "tech_stack", "style_preferences", "known_issues"):
        if key in memory:
            pruned[key] = memory[key]

    # Prune session_history to last N
    sessions = memory.get("session_history", [])
    if sessions:
        pruned["session_history"] = sessions[-_MAX_MEMORY_SESSIONS:]

    # Prune file tree to first N paths
    file_tree = memory.get("file_tree_snapshot", [])
    if file_tree:
        pruned["file_tree_snapshot"] = file_tree[:_MAX_MEMORY_FILE_PATHS]

    return pruned


async def _maybe_hitl_interrupt(
    state: dict,
    intent: dict,
    project_memory: dict,
    context: AgentContext,
) -> bool:
    """
    §8 — Trigger HITL interrupts for ambiguous queries.

    Returns True if any interrupt was triggered.

    When NOT to interrupt:
        - complexity == "simple"
        - project_memory is present (use established preferences)
        - Intent has clear tone, features, color_preferences
        - Modification/fix mode
        - Returning user (metadata.is_returning_user)
    """
    # Skip conditions
    complexity = intent.get("project_complexity", "simple")
    if complexity == "simple":
        return False
    if project_memory:
        return False
    if intent.get("is_modification") or intent.get("is_bug_fix"):
        return False
    # Skip for returning users (v2.1 metadata field)
    if intent.get("metadata", {}).get("is_returning_user", False):
        return False
    # Skip if dead_end_detected — no point asking more questions
    if intent.get("dead_end_detected", False):
        return False

    ask_human = context.ask_human
    triggered = False

    # Check: no tone or target_audience
    if not intent.get("tone") and not intent.get("target_audience"):
        try:
            response = await ask_human.choose(
                "What's the vibe for your site?",
                options=[
                    "Warm & inviting",
                    "Bold & energetic",
                    "Clean & professional",
                    "Playful & creative",
                    "Luxurious & premium",
                ],
                default="Warm & inviting",
                description="This helps me choose the right colors, fonts, and overall feel.",
            )
            # Feed response back into intent
            if response and hasattr(response, "value"):
                intent["tone"] = response.value
            elif isinstance(response, str):
                intent["tone"] = response
            triggered = True
        except Exception as e:
            logger.warning(f"[architecture] HITL vibe question failed (using default): {e}")
            intent["tone"] = "Warm & inviting"

    # Check: e-commerce/saas but no payment hint
    btype = intent.get("business_type", "")
    third_party = intent.get("third_party_hints", {})
    confirmed_integrations = third_party.get("confirmed", []) if isinstance(third_party, dict) else []
    has_payment_hint = any(
        p in str(confirmed_integrations).lower()
        for p in ["stripe", "paypal", "square", "payment"]
    )
    if btype in ("ecommerce", "saas", "marketplace") and not has_payment_hint:
        try:
            response = await ask_human.choose(
                "How should customers pay?",
                options=["Stripe checkout", "PayPal", "Square", "Multiple options"],
                default="Stripe checkout",
                description="I'll set up the payment integration in the blueprint.",
            )
            if response and hasattr(response, "value"):
                if isinstance(third_party, dict):
                    third_party.setdefault("confirmed", []).append(response.value)
            triggered = True
        except Exception as e:
            logger.warning(f"[architecture] HITL payment question failed (using default): {e}")
            if isinstance(third_party, dict):
                third_party.setdefault("confirmed", []).append("Stripe checkout")

    # Check: color scheme unclear
    if not intent.get("color_preferences"):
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
        except Exception as e:
            logger.warning(f"[architecture] HITL color question failed (using default): {e}")
            intent["color_preferences"] = "Light mode"

    return triggered


def _build_observability(
    state: dict,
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
    """
    §9 — Build the structured observability payload logged per execution.
    """
    intent = state.get("intent", {})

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
        # v2.1 fields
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
