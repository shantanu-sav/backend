"""
intent_agent/router.py
======================
Reads IntentOutput from context["agent_outputs"]["intent_agent"]
and returns the appropriate PipelineConfig for the orchestrator.

Called by the API layer AFTER intent_agent runs, to decide which
pipeline to execute next. The orchestrator itself is mode-agnostic —
routing logic lives here.

Pipeline Map (maps intents to actual pipelines in pipelines/definitions/):
  valid_prompt=false   → no pipeline (conversational)
  intent="new_project" → website_full pipeline (complete full-stack build)
  intent="frontend_only"→ landing_page pipeline (frontend-only with design/SEO)
  intent="modification"→ feature_add pipeline (add features to existing project)
  intent="bug_fix"     → feature_add pipeline (reused for repairs)
  intent="plan"        → website_full pipeline (planning agents only)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pipeline definitions (mapped to actual pipelines in pipelines/definitions/)
# ---------------------------------------------------------------------------

PIPELINE_MAP = {
    # New project → website_full pipeline
    "new_project": {
        "name": "website_full",
        "agents": ["content_agent", "design_agent", "seo_agent", "frontend_agent", "backend_agent", "review_agent", "deploy_agent"],
        "stop_on_failure": True,
    },
    # Frontend-only → landing_page pipeline
    "frontend_only": {
        "name": "landing_page",
        "agents": ["design_agent", "seo_agent", "content_agent", "frontend_agent", "deploy_agent"],
        "stop_on_failure": True,
    },
    # Modification → feature_add pipeline
    "modification": {
        "name": "feature_add",
        "agents": ["integration_agent", "design_agent", "frontend_agent", "backend_agent", "review_agent", "deploy_agent"],
        "stop_on_failure": True,
    },
    # Bug fix (FIX path) — TODO: create dedicated pipeline
    "bug_fix": {
        "name": "feature_add",  # Reuse feature_add for now
        "agents": ["repair_agent", "review_agent"],
        "stop_on_failure": True,
    },
    # Plan (PLAN path) — TODO: create dedicated pipeline
    "plan": {
        "name": "website_full",  # Reuse website_full but with planning agents only
        "agents": ["content_agent", "design_agent"],
        "stop_on_failure": False,
    },
}


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

class IntentRouter:
    """
    Reads IntentOutput from agent_outputs and returns routing decision.

    Usage (in API layer):
        router = IntentRouter()
        decision = router.route(agent_outputs["intent_agent"])
        if decision["should_continue"]:
            pipeline_config = decision["pipeline_config"]
            await orchestrator.run(..., pipeline=pipeline_config)
    """

    def route(self, intent_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Main routing function.

        Returns:
            {
                "should_continue": bool,
                "reason": str,
                "pipeline_name": str | None,
                "pipeline_path": str | None,
                "pipeline_agents": list[str],
                "stop_on_failure": bool,
                "intent": str | None,
                "complexity": str | None,
                "scope_type": str | None,
                "design_mode": str | None,
                "research_agent_should_call": bool,
            }
        """
        valid_prompt = intent_output.get("valid_prompt", True)
        intent = intent_output.get("intent")
        complexity = intent_output.get("complexity", "simple")
        research_agent = intent_output.get("research_agent", False)

        # Derive scope_type from scope block
        scope = intent_output.get("scope", {})
        if isinstance(scope, dict):
            has_backend = scope.get("has_backend", False)
            has_db = scope.get("has_database", False)
        else:
            has_backend = getattr(scope, "has_backend", False)
            has_db = getattr(scope, "has_database", False)

        if has_backend or has_db:
            scope_type = "fullstack"
        else:
            scope_type = "frontend"

        # ── Invalid / conversational prompt — no pipeline ──────────────────
        if not valid_prompt:
            return self._no_pipeline(
                reason="Conversational or non-actionable prompt — no pipeline triggered",
            )

        # ── No intent classified — cannot route ───────────────────────────
        if intent is None:
            return self._no_pipeline(
                reason="No intent classified — cannot route to pipeline",
            )

        # ── Plan path ──────────────────────────────────────────────────────
        if intent == "plan":
            pipeline = PIPELINE_MAP.get("plan", {})
            return self._pipeline(
                pipeline=pipeline,
                intent="plan",
                complexity=complexity,
                research_agent=research_agent,
                reason="Plan intent — routing to planning pipeline (no codegen)",
                scope_type=scope_type,
            )

        # ── Bug fix (FIX path) ─────────────────────────────────────────────
        if intent == "bug_fix":
            pipeline = PIPELINE_MAP.get("bug_fix", {})
            return self._pipeline(
                pipeline=pipeline,
                intent="bug_fix",
                complexity=complexity,
                research_agent=research_agent,
                reason="Bug fix — routing to repair agent",
                scope_type=scope_type,
            )

        # ── Frontend-only (FRONTEND-ONLY path) ────────────────────────────
        if intent == "frontend_only":
            pipeline = PIPELINE_MAP.get("frontend_only", {})
            return self._pipeline(
                pipeline=pipeline,
                intent="frontend_only",
                complexity=complexity,
                research_agent=research_agent,
                reason=f"Frontend-only — routing to landing_page pipeline",
                scope_type="frontend",
            )

        # ── Modification (FEATURE path) ────────────────────────────────────
        if intent == "modification":
            pipeline = PIPELINE_MAP.get("modification", {})
            return self._pipeline(
                pipeline=pipeline,
                intent="modification",
                complexity=complexity,
                research_agent=research_agent,
                reason=f"Modification — routing to feature_add pipeline",
                scope_type=scope_type,
            )

        # ── New project (FULL path) ────────────────────────────────────────
        if intent == "new_project":
            pipeline = PIPELINE_MAP.get("new_project", {})
            return self._pipeline(
                pipeline=pipeline,
                intent="new_project",
                complexity=complexity,
                research_agent=research_agent,
                reason=f"New project — routing to website_full pipeline",
                scope_type=scope_type,
            )

        # ── Fallback ───────────────────────────────────────────────────────
        return self._no_pipeline(
            reason=f"Unknown intent '{intent}' — cannot route",
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _derive_pipeline_path(intent: str) -> str:
        """Map intent → pipeline path label."""
        return {
            "new_project": "full",
            "bug_fix": "fix",
            "modification": "feature",
            "frontend_only": "frontend",
            "plan": "plan",
        }.get(intent, "full")

    @staticmethod
    def _derive_design_mode(intent: str) -> str:
        """Derive design mode from intent."""
        if intent == "new_project" or intent == "frontend_only" or intent == "plan":
            return "full_blueprint"
        if intent == "modification":
            return "delta"
        return "none"  # bug_fix

    def _pipeline(
        self,
        pipeline: Dict[str, Any],
        intent: str,
        complexity: str,
        research_agent: bool,
        reason: str,
        scope_type: str = "frontend",
    ) -> Dict[str, Any]:
        agents = list(pipeline.get("agents", []))

        # Inject/remove content_agent based on the research_agent flag
        if research_agent and "content_agent" not in agents:
            agents.insert(0, "content_agent")
        elif not research_agent and "content_agent" in agents:
            agents.remove("content_agent")

        pipeline_path = self._derive_pipeline_path(intent)
        design_mode = self._derive_design_mode(intent)

        summary = f"pipeline_path={pipeline_path} scope={scope_type} complexity={complexity} design={design_mode}"
        logger.info(f"IntentRouter: {reason} | agents={agents}")

        return {
            "should_continue": True,
            "reason": summary,
            "pipeline_name": pipeline.get("name", "build"),
            "pipeline_path": pipeline_path,
            "pipeline_agents": agents,
            "stop_on_failure": pipeline.get("stop_on_failure", True),
            "intent": intent,
            "complexity": complexity,
            "scope_type": scope_type,
            "design_mode": design_mode,
            "research_agent_should_call": research_agent,
        }

    def _no_pipeline(self, reason: str) -> Dict[str, Any]:
        logger.info(f"IntentRouter: no pipeline — {reason}")
        return {
            "should_continue": False,
            "reason": reason,
            "pipeline_name": None,
            "pipeline_path": None,
            "pipeline_agents": [],
            "stop_on_failure": False,
            "intent": None,
            "complexity": None,
            "scope_type": None,
            "design_mode": None,
            "research_agent_should_call": False,
        }


# Module-level singleton
intent_router = IntentRouter()
