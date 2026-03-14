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
        blueprint_dict, validation, attempt, model_used, llm_duration_ms = (
            await self._generate_blueprint(context, prep)
        )

        # Step 3: Score quality, attach handoff metadata, build observability
        result = self._score_and_finalize(
            prep, blueprint_dict, validation, attempt,
            model_used, llm_duration_ms,
        )

        # Step 4: Persist blueprint to dual-layer context (Redis L1 + Postgres L2)
        try:
            await context.ctx.write("architecture", result, agent_name="architecture")
            logger.info("[architecture] Blueprint saved to dual-layer context")
        except Exception as exc:
            logger.warning(f"[architecture] Failed to persist blueprint to context: {exc}")

        return result

    # ── §3, §5 — Prepare Context ────────────────────────────────────────

    async def _prepare_context(self, context: AgentContext) -> Dict[str, Any]:
        """Extract intent, routing, project memory from Redis context, with state fallback."""
        state = {
            "prompt": context.prompt,
            "session_id": context.session_id,
            "project_uid": context.project_uid,
            "user_id": context.user_id,
            "agent_outputs": context.get("agent_outputs", {}),
            "metadata": context.get("metadata", {}),
        }

        # ── Intent: Redis L1 → Postgres L2 → in-memory state fallback ──
        intent: Dict[str, Any] = {}
        routing: Dict[str, Any] = {}
        try:
            intent = await context.ctx.read("intent")
        except Exception as exc:
            logger.warning(f"[architecture] ctx.read('intent') failed: {exc}")

        if intent:
            routing = intent.get("routing", {})
            logger.info(f"[architecture] Intent loaded from Redis context — keys={list(intent.keys())}")
        else:
            logger.info("[architecture] Redis miss — falling back to in-memory state for intent")
            intent, routing = extract_intent_and_routing(state)

        is_mod = intent.get("intent") == "modification"

        # ── Project memory: context history (Postgres) → metadata fallback ──
        project_memory: Dict[str, Any] = {}
        try:
            svc = context.memory._get_context_history_service()
            project_memory = svc.get_context_history(
                project_uid=context.project_uid,
                user_id=context.user_id,
                workspace_id=context.get("metadata", {}).get("workspace_id"),
            ) or {}
        except Exception as exc:
            logger.warning(f"[architecture] context history load failed: {exc}")

        if not project_memory:
            project_memory = state.get("metadata", {}).get("project_memory", {})

        project_memory = self._prune_project_memory(project_memory)

        # ── Persist pruned project memory to dual-layer context for downstream agents ──
        if project_memory:
            try:
                await context.ctx.write("project_memory", project_memory, agent_name="architecture")
                logger.info("[architecture] Pruned project memory saved to dual-layer context")
            except Exception as exc:
                logger.warning(f"[architecture] Failed to persist project_memory to context: {exc}")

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

    # ── §2, §7 — Generate Blueprint ───────────────────────────────────

    async def _generate_blueprint(
        self, context: AgentContext, prep: Dict[str, Any],
    ) -> Tuple[dict, ValidationResult, int, str, float]:
        """
        Call LLM, validate, retry once on failure.

        Returns:
            (blueprint_dict, validation, attempt, model_used, llm_duration_ms)
        """
        state = prep["state"]
        intent = prep["intent"]
        routing = prep["routing"]
        is_mod = prep["is_mod"]
        project_memory = prep["project_memory"]
        existing_file_paths = prep["existing_file_paths"]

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
            return validation.blueprint.model_dump(), validation, 1, model_used, llm_duration_ms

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
            return validation.blueprint.model_dump(), validation, 2, model_used, llm_duration_ms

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
    ) -> Dict[str, Any]:
        """Quality scoring, observability, and downstream handoff."""
        intent = prep["intent"]

        # Inject pipeline-managed fields (not generated by LLM)
        bp_dict = self._inject_pipeline_fields(bp_dict, intent)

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
        features = scope.get("features", [])

        # dev_mode from top-level metadata (controls backend file injection)
        dev_mode = state.get("metadata", {}).get("dev_mode", False)

        user_msg = USER_TEMPLATE.format(
            user_message=state.get("prompt", ""),
            intent_json=intent_json,
            routing_json=routing_json,
            project_memory=memory_json,
            similarity_matches="No similar projects found.",
            routing_mode=routing.get("pipeline_path", "full") if routing else "full",
            complexity=intent.get("complexity", "standard"),
            has_backend=intent.get("needs_backend", False),
            has_database=intent.get("needs_database", False),
            has_auth="auth" in features,
            dev_mode=dev_mode,
            business_type_raw=intent.get("business_type", "unknown"),
            third_party_hints=", ".join(intent.get("third_party_hints", [])) or "none",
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
    def _inject_pipeline_fields(bp_dict: dict, intent: dict) -> dict:
        """Inject framework, seo_framework, dependencies, and similarity_matches — fields managed by the pipeline, not the LLM.

        Inserts them in canonical field order so downstream consumers see a
        consistent shape regardless of what the LLM returned.
        """
        scope = intent.get("scope", {})

        # framework — derived from intent flags
        has_backend = intent.get("needs_backend", False)
        has_database = intent.get("needs_database", False)
        framework = {
            "frontend": "nextjs-14-app-router",
            "backend": "fastapi" if has_backend else "none",
            "css": "tailwindcss",
            "database": "supabase-postgresql" if has_database else "none",
            "runtime": "node-20",
        }

        # seo_framework — always the same defaults
        seo_framework = {
            "renderer": "nextjs-app-router",
            "metadata_api": "next/metadata",
            "sitemap": "client/src/app/sitemap.ts",
            "robots": "client/src/app/robots.ts",
            "structured_data": "JSON-LD",
            "og_images": "client/src/app/opengraph-image.tsx",
        }

        # dependencies — derived from intent flags
        dependencies: Dict[str, Any] = {
            "frontend": ["next@15", "react@18", "react-dom@18", "tailwindcss@3", "lucide-react"],
        }
        if has_backend:
            dependencies["backend"] = ["fastapi", "uvicorn[standard]", "supabase", "pydantic", "python-dotenv"]
        else:
            dependencies["backend"] = None

        # Build ordered dict: framework first, then LLM fields, injected fields in canonical positions
        ordered: Dict[str, Any] = {"framework": framework}
        for key, value in bp_dict.items():
            if key in ("framework", "seo_framework", "dependencies", "similarity_matches"):
                continue  # skip any LLM-generated versions
            ordered[key] = value
            # Insert dependencies after db_schema_sketch (canonical position)
            if key == "db_schema_sketch":
                ordered["dependencies"] = dependencies
            # Insert seo_framework after integration_requirements (canonical position)
            if key == "integration_requirements":
                ordered["seo_framework"] = seo_framework

        # Fallbacks if anchor keys weren't in bp_dict
        if "dependencies" not in ordered:
            ordered["dependencies"] = dependencies
        if "seo_framework" not in ordered:
            ordered["seo_framework"] = seo_framework

        # similarity_matches — always injected as empty list
        ordered["similarity_matches"] = []

        return ordered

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
            "complexity": intent.get("complexity", "unknown"),
            "business_type": intent.get("business_type", "unknown"),
            "is_modification": intent.get("intent") == "modification",
            "validation_errors": validation_errors,
            "retry_count": max(0, attempt - 1),
            "needs_backend": intent.get("needs_backend", False),
            "needs_database": intent.get("needs_database", False),
            "intent_classification": intent.get("intent", "unknown"),
            "tone": intent.get("tone", "unknown"),
            "third_party_hints": intent.get("third_party_hints", []),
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
