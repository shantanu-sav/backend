"""
Intent Classification Module
=============================

Standalone intent classification and pipeline routing.

This module is NOT a LangGraph agent — it runs BEFORE the graph is built.
The orchestrator calls ``IntentClassifier.intent_route()`` to determine
which pipeline + agents to execute, then passes the intent output into
the graph state so downstream agents can read it.

Usage::

    from app.orchestrator.intent import intent_classifier

    result = await intent_classifier.intent_route(
        prompt="Build me a portfolio website",
        session_id="proj_abc",
        project_uid="proj_abc",
        user_id=42,
        metadata={},
    )

    pipeline_name = result.pipeline_name      # "website_full"
    intent_output = result.intent_output      # 60+ field dict
    agent_names   = result.agent_names        # ["design_agent", ...]
"""

from ..utils.intent_classifier import IntentClassifier, IntentRouteResult, intent_classifier

__all__ = [
    "IntentClassifier",
    "IntentRouteResult",
    "intent_classifier",
]
