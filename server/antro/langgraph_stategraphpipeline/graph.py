"""TODO 1.4 + 1.5 — Full Build Graph Compilation & Checkpointer.

Compiles the full 12-agent pipeline as a LangGraph StateGraph with:
- 12 agent nodes (from nodes.py)
- 5 HITL checkpoint nodes (from checkpoints.py)
- Sequential, parallel (fan-out/fan-in), and conditional edges
- RedisSaver checkpointer for automatic state persistence

Graph topology::

    START → intent → hitl_after_intent → design → hitl_after_design
                                                         │
                                           ┌─────────────┼─────────────┐
                                           ↓             ↓             ↓
                                          seo         content      database
                                           │             │             │
                                           └──────┬──────┘─────┬──────┘
                                                  ↓            ↓
                                              frontend      backend
                                                  │            │
                                                  ↓            │
                                          hitl_after_frontend  │
                                                  │            │
                                                  └─────┬──────┘
                                                        ↓
                                                   integration
                                                        ↓
                                                     testing
                                                     ╱    ╲
                                              (fail)╱      ╲(pass)
                                                   ↓        ↓
                                                repair  hitl_after_testing
                                                   │        ↓
                                                   └→   deployment
                                                          ↓
                                                    hitl_before_deploy
                                                          ↓
                                                        audit
                                                          ↓
                                                         END
"""

from __future__ import annotations

import logging
from typing import Any

from savannah.models.state import PipelineState

logger = logging.getLogger("savannah.orchestrator.graph")

# ---------------------------------------------------------------------------
# LangGraph imports with graceful fallback
# ---------------------------------------------------------------------------

try:
    from langgraph.graph import END, START, StateGraph

    _LANGGRAPH_AVAILABLE = True
except ImportError:
    logger.warning("langgraph not installed — graph compilation will fail")
    _LANGGRAPH_AVAILABLE = False
    StateGraph = None  # type: ignore[assignment, misc]
    START = "__start__"  # type: ignore[assignment]
    END = "__end__"  # type: ignore[assignment]

try:
    from langgraph.checkpoint.redis import RedisSaver

    _REDIS_SAVER_AVAILABLE = True
except ImportError:
    logger.info("langgraph-checkpoint-redis not installed — using memory checkpointer or None")
    _REDIS_SAVER_AVAILABLE = False
    RedisSaver = None  # type: ignore[assignment, misc]


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------


def build_full_graph(
    checkpointer: Any | None = None,
    redis_url: str | None = None,
) -> Any:
    """Build and compile the full Savannah pipeline graph.

    Args:
        checkpointer: Pre-configured LangGraph checkpointer. If None and
            redis_url is provided, creates a RedisSaver automatically.
        redis_url: Redis connection URL for RedisSaver (e.g. "redis://localhost:6379").

    Returns:
        Compiled LangGraph graph (``CompiledStateGraph``)
    """
    if not _LANGGRAPH_AVAILABLE:
        raise ImportError("langgraph is required to build the pipeline graph. pip install langgraph")

    # Lazy imports to avoid circular deps at module level
    from savannah.orchestrator.checkpoints import (
        hitl_after_design,
        hitl_after_frontend,
        hitl_after_intent,
        hitl_after_testing,
        hitl_before_deploy,
    )
    from savannah.orchestrator.nodes import (
        run_audit,
        run_backend,
        run_content,
        run_database,
        run_deployment,
        run_architecture,
        run_frontend,
        run_integration,
        run_intent,
        run_repair,
        run_seo,
        run_testing,
    )
    from savannah.orchestrator.routing import route_after_testing

    graph = StateGraph(PipelineState)

    # ── Add agent nodes (12) ──────────────────────────────────────────
    graph.add_node("intent", run_intent)
    graph.add_node("architecture", run_architecture)
    graph.add_node("seo", run_seo)
    graph.add_node("content", run_content)
    graph.add_node("database", run_database)
    graph.add_node("frontend", run_frontend)
    graph.add_node("backend", run_backend)
    graph.add_node("integration", run_integration)
    graph.add_node("testing", run_testing)
    graph.add_node("repair", run_repair)
    graph.add_node("deployment", run_deployment)
    graph.add_node("audit", run_audit)

    # ── Add HITL checkpoint nodes (5) ─────────────────────────────────
    graph.add_node("hitl_after_intent", hitl_after_intent)
    graph.add_node("hitl_after_design", hitl_after_design)
    graph.add_node("hitl_after_frontend", hitl_after_frontend)
    graph.add_node("hitl_after_testing", hitl_after_testing)
    graph.add_node("hitl_before_deploy", hitl_before_deploy)

    # ── Sequential edges (START → Intent → Design) ───────────────────
    graph.add_edge(START, "intent")
    graph.add_edge("intent", "hitl_after_intent")
    graph.add_edge("hitl_after_intent", "architecture")
    graph.add_edge("architecture", "hitl_after_design")

    # ── Fan-out: Design → parallel [SEO, Content, Database] ──────────
    graph.add_edge("hitl_after_design", "seo")
    graph.add_edge("hitl_after_design", "content")
    graph.add_edge("hitl_after_design", "database")

    # ── Fan-in: [SEO, Content, Database] → Frontend + Backend ────────
    # LangGraph waits for ALL incoming edges before executing a node
    graph.add_edge("seo", "frontend")
    graph.add_edge("content", "frontend")
    graph.add_edge("database", "frontend")
    graph.add_edge("seo", "backend")
    graph.add_edge("content", "backend")
    graph.add_edge("database", "backend")

    # ── Frontend → HITL → Integration (Backend also feeds Integration) ─
    graph.add_edge("frontend", "hitl_after_frontend")
    graph.add_edge("hitl_after_frontend", "integration")
    graph.add_edge("backend", "integration")

    # ── Integration → Testing ────────────────────────────────────────
    graph.add_edge("integration", "testing")

    # ── Conditional: Testing → Repair or HITL ────────────────────────
    graph.add_conditional_edges(
        "testing",
        route_after_testing,
        {
            "repair": "repair",
            "hitl_after_testing": "hitl_after_testing",
        },
    )

    # ── Repair → Testing (retry) ─────────────────────────────────────
    graph.add_edge("repair", "testing")

    # ── HITL after Testing → Deployment → HITL before Deploy → Audit → END
    graph.add_edge("hitl_after_testing", "deployment")
    graph.add_edge("deployment", "hitl_before_deploy")
    graph.add_edge("hitl_before_deploy", "audit")
    graph.add_edge("audit", END)

    # ── Configure checkpointer ───────────────────────────────────────
    if checkpointer is None and redis_url and _REDIS_SAVER_AVAILABLE:
        checkpointer = RedisSaver(redis_url=redis_url)
        logger.info("Created RedisSaver checkpointer: %s", redis_url)

    # ── Compile ──────────────────────────────────────────────────────
    compiled = graph.compile(checkpointer=checkpointer)
    logger.info("Full pipeline graph compiled: 17 nodes, checkpointer=%s", type(checkpointer).__name__ if checkpointer else "None")
    return compiled


def get_thread_config(build_id: str) -> dict[str, Any]:
    """Build the LangGraph config dict for a specific build.

    Thread ID = build_id. This enables any worker to resume any build.

    Usage::

        config = get_thread_config("build-abc123")
        result = compiled_graph.invoke(initial_state, config=config)
    """
    return {"configurable": {"thread_id": build_id}}
