"""
intent_agent/__init__.py
========================
Exports IntentAgent and IntentRouter.
Registration with AgentRegistry happens here so importing this
package is sufficient for the orchestrator to discover the agent.
"""

from .intent_agent import IntentAgent
from .route import IntentRouter, intent_router
from .schema import DiscussionOutput, IntentOutput, ValidationResult
from .validator import validate_intent_input, validate_intent_output

__all__ = [
    "IntentAgent",
    "IntentRouter",
    "intent_router",
    "IntentOutput",
    "DiscussionOutput",
    "ValidationResult",
    "validate_intent_input",
    "validate_intent_output",
]

# ---------------------------------------------------------------------------
# Register with orchestrator AgentRegistry
# ---------------------------------------------------------------------------
# This runs once on import. The registry singleton is shared across the app.
# Guarded with try/except so tests can import this module without the full
# orchestrator stack being available.
try:
    from app.orchestrator.agent_registry import agent_registry
    agent_registry.register(IntentAgent())
except ImportError:
    pass  # Running outside the full app context (e.g. tests)
