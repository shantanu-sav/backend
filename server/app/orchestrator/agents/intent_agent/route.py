"""
intent_agent/router.py
======================
Reads IntentOutput and returns routing decision.

Pipeline Map:
  Non-build mode    -> no pipeline (return should_continue=false)
  new_project       -> full pipeline (full_simple, full_standard, full_complex)
  modification      -> feature pipeline (feature_frontend, feature_fullstack)
  bug_fix           -> fix pipeline
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pipeline definitions
# ---------------------------------------------------------------------------

PIPELINE_MAP = {
    # New project pipelines
    "full_simple": {
        "agents": ["research_agent", "architecture_agent", "content_agent", "seo_agent",
                    "frontend_agent", "deploy_agent"],
        "path": "full",
    },
    "full_standard": {
        "agents": ["research_agent", "architecture_agent", "content_agent", "seo_agent",
                    "frontend_agent", "backend_agent", "deploy_agent"],
        "path": "full",
    },
    "full_complex": {
        "agents": ["research_agent", "architecture_agent", "content_agent", "seo_agent",
                    "frontend_agent", "backend_agent", "deploy_agent"],
        "path": "full",
    },
    # Modification pipelines
    "feature_frontend": {
        "agents": ["research_agent", "architecture_agent", "frontend_agent", "deploy_agent"],
        "path": "feature",
    },
    "feature_fullstack": {
        "agents": ["research_agent", "architecture_agent", "frontend_agent",
                    "backend_agent", "deploy_agent"],
        "path": "feature",
    },
    # Bug fix pipeline
    "fix": {
        "agents": ["research_agent", "architecture_agent", "frontend_agent",
                    "backend_agent", "deploy_agent"],
        "path": "fix",
    },
}

# Quick lookup: pipeline_name -> agent list
PIPELINE_AGENTS: Dict[str, list] = {
    name: v["agents"] for name, v in PIPELINE_MAP.items()
}


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

class IntentRouter:
    """
    Reads IntentOutput dict and returns routing decision.
    """

    def route(self, intent_output: Dict[str, Any]) -> Dict[str, Any]:
        """
        Main routing function. Adds a 'routing' block to intent_output and returns it.
        """
        intent = intent_output.get("intent")
        valid_prompt = intent_output.get("valid_prompt", True)
        complexity = intent_output.get("complexity", "simple")
        needs_backend = intent_output.get("needs_backend", False)

        # Non-build / invalid prompt
        if intent == "discussion" or not intent or not valid_prompt:
            routing = {
                "should_continue": False,
                "reason": "Non-build mode - no pipeline triggered",
                "pipeline_name": None,
                "pipeline_path": None,
            }
            intent_output["routing"] = routing
            logger.info(f"IntentRouter: no pipeline - {routing['reason']}")
            return intent_output

        # Bug fix
        if intent == "bug_fix":
            scope = "fullstack" if needs_backend else "frontend"
            pipeline_name = "fix"
            pipeline = PIPELINE_MAP[pipeline_name]
            routing = self._build_routing(
                pipeline_name=pipeline_name,
                pipeline_path=pipeline["path"],
                scope=scope,
                complexity=complexity,
                design="none",
            )
            intent_output["routing"] = routing
            return intent_output

        # Modification
        if intent == "modification":
            scope = "fullstack" if needs_backend else "frontend"
            pipeline_name = f"feature_{scope}"
            pipeline = PIPELINE_MAP.get(pipeline_name, PIPELINE_MAP["feature_frontend"])
            routing = self._build_routing(
                pipeline_name=pipeline_name,
                pipeline_path=pipeline["path"],
                scope=scope,
                complexity=complexity,
                design="delta",
            )
            intent_output["routing"] = routing
            return intent_output

        # New project
        if intent == "new_project":
            scope = "fullstack" if needs_backend else "frontend"
            pipeline_name = f"full_{complexity}"
            pipeline = PIPELINE_MAP.get(pipeline_name, PIPELINE_MAP["full_simple"])
            routing = self._build_routing(
                pipeline_name=pipeline_name,
                pipeline_path=pipeline["path"],
                scope=scope,
                complexity=complexity,
                design="full_blueprint",
            )
            intent_output["routing"] = routing
            return intent_output

        # Fallback
        routing = {
            "should_continue": False,
            "reason": f"Unknown intent '{intent}' - cannot route",
            "pipeline_name": None,
            "pipeline_path": None,
        }
        intent_output["routing"] = routing
        logger.info(f"IntentRouter: no pipeline - {routing['reason']}")
        return intent_output

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_routing(
        self,
        pipeline_name: str,
        pipeline_path: str,
        scope: str,
        complexity: str,
        design: str,
    ) -> Dict[str, Any]:
        reason = f"pipeline_path={pipeline_path} scope={scope} complexity={complexity} design={design}"
        logger.info(f"IntentRouter: {reason} | pipeline={pipeline_name}")
        return {
            "should_continue": True,
            "reason": reason,
            "pipeline_name": pipeline_name,
            "pipeline_path": pipeline_path,
        }


# Module-level singleton
intent_router = IntentRouter()
