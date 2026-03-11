"""TODO 1.6 — Partial Update Subgraph Builder.

Dynamically constructs a minimal LangGraph StateGraph containing only
the affected agents + Testing + Deployment for partial site updates.

Examples:
- Text change     → [Content → Frontend → Testing → Deployment]
- New page        → [Content → SEO → Database → Frontend → Backend → Integration → Testing → Deployment]
- Color change    → [Design → Frontend → Testing → Deployment]
- Bug fix         → [Repair → Testing → Deployment]

Reuses the same node functions from the full graph — they read
``change_request`` and ``affected_files`` from state to operate in
update mode rather than create-from-scratch mode.
"""

from __future__ import annotations

import logging
from typing import Any

from savannah.models.state import AGENT_DEPENDENCIES, PipelineState

logger = logging.getLogger("savannah.orchestrator.subgraph")

# Agents that are ALWAYS appended to an update subgraph
_MANDATORY_TAIL = ["testing", "deployment"]

# Full pipeline order for sorting agents into a valid execution sequence
_PIPELINE_ORDER = [
    "intent", "architecture", "seo", "content", "database",
    "frontend", "backend", "integration",
    "testing", "repair", "deployment", "audit",
]


def build_update_subgraph(
    affected_agents: list[str],
    checkpointer: Any | None = None,
) -> Any:
    """Build a minimal StateGraph for a partial update.

    Args:
        affected_agents: List of agent names that need to re-run.
            e.g. ["content", "frontend"] for a text change.
        checkpointer: LangGraph checkpointer (same RedisSaver as full graph).

    Returns:
        Compiled LangGraph graph for the update pipeline.
    """
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError:
        raise ImportError("langgraph is required. pip install langgraph")

    from savannah.orchestrator.nodes import ALL_NODE_FUNCTIONS

    # 1. Build the complete set of agents (affected + mandatory tail)
    agent_set = set(affected_agents)
    for mandatory in _MANDATORY_TAIL:
        agent_set.add(mandatory)

    # 2. Sort into valid pipeline order
    ordered = [a for a in _PIPELINE_ORDER if a in agent_set]

    if not ordered:
        raise ValueError("No valid agents provided for update subgraph")

    logger.info("Update subgraph agents (ordered): %s", ordered)

    # 3. Build the graph
    graph = StateGraph(PipelineState)

    # Add only the needed nodes
    for agent_name in ordered:
        node_fn = ALL_NODE_FUNCTIONS.get(agent_name)
        if node_fn is None:
            raise ValueError(f"No node function registered for agent '{agent_name}'")
        graph.add_node(agent_name, node_fn)

    # 4. Wire edges — sequential chain in pipeline order
    # For updates, we use a simple sequential chain rather than
    # the full fan-out/fan-in topology since the change is scoped.
    graph.add_edge(START, ordered[0])

    for i in range(len(ordered) - 1):
        graph.add_edge(ordered[i], ordered[i + 1])

    graph.add_edge(ordered[-1], END)

    # 5. Compile with same checkpointer
    compiled = graph.compile(checkpointer=checkpointer)
    logger.info(
        "Update subgraph compiled: %d nodes [%s]",
        len(ordered),
        " → ".join(ordered),
    )
    return compiled


def infer_affected_agents(change_type: str, affected_files: dict | None = None) -> list[str]:
    """Infer which agents need to re-run based on change type.

    This is a helper for the Change Analyzer (Phase 5) to determine
    the minimal set of agents.

    Args:
        change_type: Category of change (text, design, feature, page, bug_fix, full)
        affected_files: Optional dict of file paths that changed

    Returns:
        List of agent names to include in update subgraph
    """
    _CHANGE_TYPE_MAP: dict[str, list[str]] = {
        "text": ["content", "frontend"],
        "design": ["architecture", "frontend"],
        "seo": ["seo", "frontend"],
        "database": ["database", "backend"],
        "feature": ["content", "seo", "database", "frontend", "backend", "integration"],
        "page": ["content", "seo", "database", "frontend", "backend", "integration"],
        "bug_fix": ["repair"],
        "integration": ["integration", "frontend", "backend"],
        "full": ["architecture", "seo", "content", "database", "frontend", "backend", "integration"],
    }

    agents = _CHANGE_TYPE_MAP.get(change_type, ["frontend"])
    logger.info("Change type '%s' → affected agents: %s", change_type, agents)
    return agents
