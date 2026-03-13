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

# Default recovery strategy for each agent type.
# Maps agent_name → ErrorAction that should be taken when that agent fails.
# Used as fallback when no error-code-specific override exists.
#
# Strategy guide:
# - ABORT: Critical agents that block pipeline progress (intent, architecture, testing)
# - DEGRADE: Agents with sensible defaults available (seo, content, database)
# - REPAIR: Agents with retry mechanisms (frontend, backend)
# - SKIP: Non-critical integrations that can be omitted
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

# Error-code-specific overrides that take precedence over agent defaults.
# Maps (agent_name, error_code) → ErrorAction override.
# Use "*" as agent_name wildcard to apply to all agents.
#
# Checked in order:
# 1. Specific (agent_name, error_code) pair
# 2. Wildcard ("*", error_code) pair
# 3. Agent default from _AGENT_DEFAULT_STRATEGY
#
# Examples:
# - ("*", "missing_input") → REQUEST_INPUT for any agent
# - ("audit", "secrets_found") → ABORT immediately
# - ("seo", "timeout") → DEGRADE with defaults
_ERROR_OVERRIDES: dict[tuple[str, str], ErrorAction] = {
    ("*", "missing_input"): ErrorAction.REQUEST_INPUT,
    ("*", "missing_api_key"): ErrorAction.REQUEST_INPUT,
    ("audit", "secrets_found"): ErrorAction.ABORT,
    ("seo", "timeout"): ErrorAction.DEGRADE,
    ("content", "timeout"): ErrorAction.DEGRADE,
    ("database", "timeout"): ErrorAction.DEGRADE,
    ("integration", "timeout"): ErrorAction.SKIP,
}

# Fallback data structures for agents that support DEGRADE strategy.
# When an agent fails with ErrorAction.DEGRADE, the router returns these
# defaults instead of aborting the pipeline. This allows downstream agents
# to continue with safe placeholder data.
#
# All defaults include "_degraded": True flag for downstream detection.
# Used by: SEO Agent, Content Agent, Database Agent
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
        """Determine recovery strategy for a failed agent.
        
        Decision order:
        1. Check (agent_name, error.code) specific override
        2. Check ("*", error.code) wildcard override
        3. Check error.recoverable flag (False → ABORT)
        4. Use agent's default strategy
        
        Args:
            agent_name: Agent identifier (e.g. "frontend", "seo", "content")
            error: AgentError with code, message, recoverable flag
            
        Returns:
            ErrorAction enum: ABORT, DEGRADE, REPAIR, SKIP, or REQUEST_INPUT
            
        Examples:
            >>> error_router.handle("seo", AgentError(code="timeout", recoverable=True))
            ErrorAction.DEGRADE
            
            >>> error_router.handle("frontend", AgentError(code="build_failed", recoverable=True))
            ErrorAction.REPAIR
        """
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
        """Get degrade defaults for an agent.
        
        Returns a shallow copy of the default data structure for agents
        that support the DEGRADE strategy. If no defaults exist, returns
        a minimal dict with "_degraded": True.
        
        Args:
            agent_name: Agent identifier (e.g. "seo", "content", "database")
            
        Returns:
            Dict containing safe fallback data with "_degraded": True flag
            
        Examples:
            >>> error_router.get_defaults("seo")
            {"meta_tags": {}, "open_graph": {}, "_degraded": True, ...}
            
            >>> error_router.get_defaults("unknown_agent")
            {"_degraded": True, "_reason": "No defaults for unknown_agent"}
        """
        defaults = _DEGRADE_DEFAULTS.get(agent_name)
        if defaults is None:
            return {"_degraded": True, "_reason": f"No defaults for {agent_name}"}
        return dict(defaults)

    def build_degraded_output(self, agent_name: str, error: AgentError) -> dict[str, Any]:
        """Build serialized AgentOutput with fallback defaults.
        
        Creates a complete AgentOutput in degraded state with default data,
        error info, and proper status flags. Useful for returning from node
        functions when DEGRADE strategy is selected.
        
        Args:
            agent_name: Agent identifier for defaults lookup
            error: AgentError that triggered degradation
            
        Returns:
            Serialized AgentOutput dict ready for state update
            
        Example:
            >>> error_router.build_degraded_output("seo", AgentError(code="timeout"))
            {
                "status": "degraded",
                "data": {"meta_tags": {}, "_degraded": True, ...},
                "errors": [{"code": "timeout", ...}],
                ...
            }
        """
        return AgentOutput.degraded(agent_name, self.get_defaults(agent_name), error).model_dump()


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

error_router = ErrorRouter()
"""Singleton instance of ErrorRouter for use across the pipeline.

Import and use directly in node functions:

    from savannah.orchestrator.errors import error_router, ErrorAction
    
    if output.is_failed:
        action = error_router.handle("seo", output.errors[0])
        if action == ErrorAction.DEGRADE:
            return {"seo_output": error_router.get_defaults("seo")}
"""
