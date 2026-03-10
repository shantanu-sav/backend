"""
Pipeline Routing Functions
===========================

Conditional routing logic for dynamic pipeline execution.

This module contains routing functions used by LangGraph to make
runtime decisions about pipeline flow.

Key Concepts:
- Router Functions: Return next node name(s) or Send objects
- Fan-out Routers: Use Send API to spawn parallel branches
- Fan-in Nodes: Sync barriers that wait for parallel completion

Example::

    from .conditions import route_by_plan, route_precode_fanout
    
    # Add conditional edge in GraphBuilder
    graph.add_conditional_edges(
        "intent",
        route_by_plan,
        {"full": "architecture", "fix": "repair", "feature": "integration"}
    )
"""

from .conditions import (
    route_by_plan,
    route_precode_fanout,
    route_codegen_fanout,
    route_after_codegen,
    route_after_testing,
    route_after_audit,
)

__all__ = [
    "route_by_plan",
    "route_precode_fanout",
    "route_codegen_fanout",
    "route_after_codegen",
    "route_after_testing",
    "route_after_audit",
]
