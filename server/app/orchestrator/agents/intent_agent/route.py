"""
intent_agent/router.py
======================
Reads IntentOutput from context["agent_outputs"]["intent_agent"]
and returns the appropriate PipelineConfig for the orchestrator.

Called by the API layer AFTER intent_agent runs, to decide which
pipeline to execute next. The orchestrator itself is mode-agnostic —
routing logic lives here.

Pipeline Map:
  discuss mode        → no pipeline (return None)
  dead_end_detected   → no pipeline (return None)
  new_project/simple  → ["research_agent", "architecture_agent", "code_gen_agent", "infra_agent"]
  new_project/standard→ ["research_agent", "architecture_agent", "code_gen_agent", "db_agent", "infra_agent"]
  new_project/complex → ["research_agent", "architecture_agent", "code_gen_agent", "db_agent", "auth_agent", "infra_agent"]
  modification        → ["code_gen_agent"] (or with db_agent if fullstack)
  bug_fix             → ["repair_agent"]
  resume_intent       → ["state_restore_agent"]
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pipeline definitions
# ---------------------------------------------------------------------------

# Agent names must match what's registered in the AgentRegistry
PIPELINE_MAP = {
    # New project — simple
    ("new_project", "simple"): {
        "name": "build_simple",
        "agents": ["research_agent", "architecture_agent", "code_gen_agent", "infra_agent"],
        "stop_on_failure": True,
    },
    # New project — standard
    ("new_project", "standard"): {
        "name": "build_standard",
        "agents": ["research_agent", "architecture_agent", "code_gen_agent", "db_agent", "infra_agent"],
        "stop_on_failure": True,
    },
    # New project — complex
    ("new_project", "complex"): {
        "name": "build_complex",
        "agents": ["research_agent", "architecture_agent", "code_gen_agent", "db_agent", "auth_agent", "infra_agent"],
        "stop_on_failure": True,
    },
    # Modification — frontend only
    ("modification", "frontend"): {
        "name": "modify_frontend",
        "agents": ["code_gen_agent"],
        "stop_on_failure": True,
    },
    # Modification — backend or fullstack
    ("modification", "backend"): {
        "name": "modify_backend",
        "agents": ["code_gen_agent", "db_agent"],
        "stop_on_failure": True,
    },
    ("modification", "fullstack"): {
        "name": "modify_fullstack",
        "agents": ["code_gen_agent", "db_agent"],
        "stop_on_failure": True,
    },
    # Bug fix
    ("bug_fix", "any"): {
        "name": "bug_fix",
        "agents": ["repair_agent"],
        "stop_on_failure": True,
    },
    # Resume
    ("resume", "any"): {
        "name": "resume",
        "agents": ["state_restore_agent"],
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
                "pipeline_agents": list[str],
                "stop_on_failure": bool,
                "intent": str | None,
                "mode": str,
                "complexity": str,
                "research_agent_should_call": bool,
            }
        """
        mode = intent_output.get("request_mode", "build")
        intent = intent_output.get("intent")
        is_resume = intent_output.get("is_resume_intent", False)
        is_bug_fix = intent_output.get("is_bug_fix", False)
        dead_end = intent_output.get("dead_end_detected", False)
        task_complexity = intent_output.get("task_complexity", "simple")
        modification_scope = intent_output.get("modification_scope")
        research = intent_output.get("research_agent", {})

        # ── Discussion mode — no pipeline ──────────────────────────────────
        if mode != "build":
            return self._no_pipeline(
                reason=f"Discussion mode ({mode}) — no pipeline triggered",
                mode=mode,
            )

        # ── Dead end — halt ────────────────────────────────────────────────
        if dead_end:
            return self._no_pipeline(
                reason=f"Dead end detected: {intent_output.get('dead_end_reason', 'unknown')}",
                mode=mode,
            )

        # ── Resume intent ──────────────────────────────────────────────────
        if is_resume:
            pipeline = PIPELINE_MAP.get(("resume", "any"), {})
            return self._pipeline(
                pipeline=pipeline,
                intent="resume",
                mode=mode,
                complexity=task_complexity,
                research=research,
                reason="Resume intent detected — restoring pipeline state",
            )

        # ── Bug fix ────────────────────────────────────────────────────────
        if is_bug_fix:
            pipeline = PIPELINE_MAP.get(("bug_fix", "any"), {})
            return self._pipeline(
                pipeline=pipeline,
                intent="bug_fix",
                mode=mode,
                complexity=task_complexity,
                research=research,
                reason="Bug fix — routing to repair agent",
            )

        # ── Modification ───────────────────────────────────────────────────
        if intent == "modification":
            scope_key = modification_scope or "frontend"
            pipeline = PIPELINE_MAP.get(
                ("modification", scope_key),
                PIPELINE_MAP[("modification", "frontend")]
            )
            return self._pipeline(
                pipeline=pipeline,
                intent="modification",
                mode=mode,
                complexity=task_complexity,
                research=research,
                reason=f"Modification ({scope_key}) — routing to code_gen",
            )

        # ── New project ────────────────────────────────────────────────────
        if intent == "new_project":
            pipeline = PIPELINE_MAP.get(
                ("new_project", task_complexity),
                PIPELINE_MAP[("new_project", "simple")]
            )
            return self._pipeline(
                pipeline=pipeline,
                intent="new_project",
                mode=mode,
                complexity=task_complexity,
                research=research,
                reason=f"New project ({task_complexity}) — full build pipeline",
            )

        # ── Fallback ───────────────────────────────────────────────────────
        return self._no_pipeline(
            reason=f"Unknown intent '{intent}' — cannot route",
            mode=mode,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _pipeline(
        self,
        pipeline: Dict[str, Any],
        intent: str,
        mode: str,
        complexity: str,
        research: Dict[str, Any],
        reason: str,
    ) -> Dict[str, Any]:
        agents = list(pipeline.get("agents", []))

        # Inject research_agent at the front if triggered
        if research.get("should_call") and "research_agent" not in agents:
            agents.insert(0, "research_agent")
        elif not research.get("should_call") and "research_agent" in agents:
            agents.remove("research_agent")

        logger.info(f"IntentRouter: {reason} | agents={agents}")

        return {
            "should_continue": True,
            "reason": reason,
            "pipeline_name": pipeline.get("name", "build"),
            "pipeline_agents": agents,
            "stop_on_failure": pipeline.get("stop_on_failure", True),
            "intent": intent,
            "mode": mode,
            "complexity": complexity,
            "research_agent_should_call": research.get("should_call", False),
        }

    def _no_pipeline(self, reason: str, mode: str) -> Dict[str, Any]:
        logger.info(f"IntentRouter: no pipeline — {reason}")
        return {
            "should_continue": False,
            "reason": reason,
            "pipeline_name": None,
            "pipeline_agents": [],
            "stop_on_failure": False,
            "intent": None,
            "mode": mode,
            "complexity": None,
            "research_agent_should_call": False,
        }


# Module-level singleton
intent_router = IntentRouter()
