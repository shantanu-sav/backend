"""TODO 1.9 — Error Strategy Router.

Routes agent failures to the appropriate recovery strategy.
Called inside node functions when agent.execute() returns a failed output.

Strategy mapping:
    Intent/Design failure    → ABORT (pipeline cannot continue)
    SEO/Content/Database     → DEGRADE (use sensible defaults, continue)
    Frontend/Backend failure → REPAIR (graph conditional edge handles retry)
    Integration failure      → SKIP (non-critical, continue)
    Audit critical           → ABORT + mandatory HITL
    Missing input            → REQUEST_INPUT (trigger interrupt)
"""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Any

from savannah.models.output import AgentError, AgentOutput

logger = logging.getLogger("savannah.orchestrator.errors")


class ErrorAction(StrEnum):
    """Recovery strategy for a failed agent."""

    ABORT = "abort"
    DEGRADE = "degrade"
    REPAIR = "repair"
    SKIP = "skip"
    REQUEST_INPUT = "request_input"


# ---------------------------------------------------------------------------
# Strategy tables
# ---------------------------------------------------------------------------

_AGENT_DEFAULT_STRATEGY: dict[str, ErrorAction] = {
    "intent": ErrorAction.ABORT,
    "architecture": ErrorAction.ABORT,
    "seo": ErrorAction.DEGRADE,
    "content": ErrorAction.DEGRADE,
    "database": ErrorAction.DEGRADE,
    "frontend": ErrorAction.REPAIR,
    "backend": ErrorAction.REPAIR,
    "integration": ErrorAction.SKIP,
    "testing": ErrorAction.ABORT,
    "repair": ErrorAction.ABORT,
    "deployment": ErrorAction.ABORT,
    "audit": ErrorAction.ABORT,
}

# (agent_name_or_wildcard, error_code) → override action
_ERROR_OVERRIDES: dict[tuple[str, str], ErrorAction] = {
    ("*", "missing_input"): ErrorAction.REQUEST_INPUT,
    ("*", "missing_api_key"): ErrorAction.REQUEST_INPUT,
    ("audit", "secrets_found"): ErrorAction.ABORT,
    ("seo", "timeout"): ErrorAction.DEGRADE,
    ("content", "timeout"): ErrorAction.DEGRADE,
    ("database", "timeout"): ErrorAction.DEGRADE,
    ("integration", "timeout"): ErrorAction.SKIP,
}

_DEGRADE_DEFAULTS: dict[str, dict[str, Any]] = {
    "seo": {
        "meta_tags": {},
        "open_graph": {},
        "json_ld": {},
        "sitemap": [],
        "robots_txt": "User-agent: *\nAllow: /",
        "keyword_strategy": {},
        "_degraded": True,
    },
    "content": {
        "pages": {},
        "global": {"site_name": "", "tagline": "", "footer_text": "", "nav_labels": {}},
        "forms": {},
        "_degraded": True,
    },
    "database": {
        "tables": [],
        "relationships": [],
        "seed_data": [],
        "migrations": [],
        "supabase_config": {},
        "_degraded": True,
    },
}


class ErrorRouter:
    """Routes agent failures to recovery strategies.

    Usage in node functions::

        if output.is_failed:
            action = error_router.handle(agent_name, output.errors[0])
            if action == ErrorAction.ABORT:
                return {"status": "failed", "errors": [...]}
            elif action == ErrorAction.DEGRADE:
                return {f"{agent_name}_output": error_router.get_defaults(agent_name)}
    """

    def handle(
        self,
        agent_name: str,
        error: AgentError,
    ) -> ErrorAction:
        """Determine recovery strategy for a failed agent."""
        # 1. Agent-specific error code override
        specific = (agent_name, error.code)
        if specific in _ERROR_OVERRIDES:
            action = _ERROR_OVERRIDES[specific]
            logger.info("ErrorRouter: %s/%s → %s (specific)", agent_name, error.code, action)
            return action

        # 2. Wildcard error code override
        wildcard = ("*", error.code)
        if wildcard in _ERROR_OVERRIDES:
            action = _ERROR_OVERRIDES[wildcard]
            logger.info("ErrorRouter: %s/%s → %s (wildcard)", agent_name, error.code, action)
            return action

        # 3. Non-recoverable → always abort
        if not error.recoverable:
            logger.warning("ErrorRouter: %s non-recoverable → ABORT", agent_name)
            return ErrorAction.ABORT

        # 4. Default for this agent
        action = _AGENT_DEFAULT_STRATEGY.get(agent_name, ErrorAction.ABORT)
        logger.info("ErrorRouter: %s/%s → %s (default)", agent_name, error.code, action)
        return action

    def get_defaults(self, agent_name: str) -> dict[str, Any]:
        """Get degrade defaults for an agent. Returns shallow copy."""
        defaults = _DEGRADE_DEFAULTS.get(agent_name)
        if defaults is None:
            return {"_degraded": True, "_reason": f"No defaults for {agent_name}"}
        return dict(defaults)

    def build_degraded_output(self, agent_name: str, error: AgentError) -> dict[str, Any]:
        """Build serialized AgentOutput with fallback defaults."""
        return AgentOutput.degraded(agent_name, self.get_defaults(agent_name), error).model_dump()


# Module-level singleton
error_router = ErrorRouter()
