"""Conditional routing functions for the LangGraph StateGraph.

These functions are used with ``graph.add_conditional_edges()`` to
implement branching logic that can't be expressed as static edges.
"""

from __future__ import annotations

import logging
from typing import Literal

logger = logging.getLogger("savannah.orchestrator.routing")


def route_after_testing(state: dict) -> Literal["repair", "hitl_after_testing"]:
    """Route after Testing agent completes.

    Decision logic:
    - Tests pass                          → hitl_after_testing (continue to deploy)
    - Tests fail, no prior repair attempt → repair (try to fix)
    - Tests fail, repair already tried    → hitl_after_testing (show errors to user)
    """
    testing_output = state.get("testing_output", {})
    repair_output = state.get("repair_output", {})

    # Check if tests passed
    test_data = testing_output.get("data", testing_output)
    test_status = testing_output.get("status", "failed")

    tests_passed = (
        test_status == "success"
        or test_data.get("build_success", False)
    )

    if tests_passed:
        logger.info("route_after_testing: tests passed → hitl_after_testing")
        return "hitl_after_testing"

    # Tests failed — check if repair was already attempted
    repair_attempted = bool(repair_output) and repair_output.get("agent_name") == "repair"

    if not repair_attempted:
        logger.info("route_after_testing: tests failed, no repair yet → repair")
        return "repair"

    # Repair already attempted and still failing → show to user
    logger.info("route_after_testing: tests failed after repair → hitl_after_testing (with errors)")
    return "hitl_after_testing"
