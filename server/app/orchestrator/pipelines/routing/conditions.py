"""
Routing Condition Functions
============================

Conditional routing logic for dynamic pipeline execution.

These functions are called by LangGraph conditional edges to determine
which node(s) to execute next based on the current state.

Design Pattern: Strategy Pattern
- Each routing function is a strategy for making routing decisions
- Functions accept PipelineState and return next node name(s)
- Can return single node name, or list of Send objects for fan-out

Example::

    from langgraph.graph import StateGraph
    from .conditions import route_precode_fanout
    
    graph = StateGraph(PipelineState)
    graph.add_conditional_edges(
        "route_precode",
        route_precode_fanout,
    )
"""

from typing import Literal, List, Any
from langgraph.graph import Send


def route_by_plan(state: dict[str, Any]) -> Literal["full", "fix", "feature", "skip"]:
    """
    Route based on execution plan from IntentAgent.
    
    This is the master router that determines the high-level pipeline flow
    after intent classification.
    
    Args:
        state: Current pipeline state with intent and execution_plan
    
    Returns:
        Route key indicating which path to take:
        - "full": Full build (Design → Code → Deploy)
        - "fix": Fix/repair existing code (Repair → Test)
        - "feature": Add feature to existing (Integration → Code)
        - "skip": Skip all phases (intent was informational)
    
    State Requirements:
        - state["execution_plan"]["type"] must be set
        
    Example::
    
        # After IntentAgent sets:
        # state["execution_plan"] = {"type": "full_build", ...}
        
        route = route_by_plan(state)  # Returns "full"
    """
    execution_plan = state.get("execution_plan", {})
    plan_type = execution_plan.get("type", "full")
    
    # Map plan types to route keys (3 pipelines: full, fix, feature)
    route_map = {
        "full_build": "full",
        "full_website": "full",
        "new_project": "full",
        "backend": "full",
        "fix_bug": "fix",
        "repair": "fix",
        "debug": "fix",
        "add_feature": "feature",
        "enhance": "feature",
        "modification": "feature",
        "integration": "feature",
        "query": "skip",
        "info": "skip"
    }
    
    return route_map.get(plan_type, "full")


def route_after_research(state: dict[str, Any]) -> str:
    """
    Route after research agent completes.

    Research always feeds into the pre-code fanout so that architecture
    and other pre-code agents have research context available.

    Returns:
        "route_precode" to trigger the pre-code fan-out.
    """
    return "route_precode"


def route_precode_fanout(state: dict[str, Any]) -> List[Send]:
    """
    Fan-out router for pre-code parallel execution.
    
    Spawns parallel branches for design, SEO, content, and integration
    based on execution plan.  Research has already run before this point.
    
    Args:
        state: Current pipeline state
    
    Returns:
        List of Send objects, each spawning a parallel branch
    
    Branches:
        - architecture: ArchitectureAgent (always included)
        - seo: SEOAgent (if needs_seo=True)
        - content: ContentAgent (if needs_content=True)
        - integration: IntegrationAgent (if needs_integration=True)
    
    Example::
    
        # Returns something like:
        # [
        #     Send("architecture", state),
        #     Send("seo", state),
        #     Send("content", state)
        # ]
    """
    execution_plan = state.get("execution_plan", {})
    sends = []
    
    # Architecture is always included
    sends.append(Send("architecture", state))
    
    # Optional agents based on plan
    if execution_plan.get("needs_seo", False):
        sends.append(Send("seo", state))
    
    if execution_plan.get("needs_content", False):
        sends.append(Send("content", state))
    
    if execution_plan.get("needs_integration", False):
        sends.append(Send("integration", state))
    
    return sends


def route_codegen_fanout(state: dict[str, Any]) -> List[Send]:
    """
    Fan-out router for code generation parallel execution.
    
    Spawns parallel branches for frontend and backend based on
    tech stack from architecture phase.
    
    Args:
        state: Current pipeline state
    
    Returns:
        List of Send objects for frontend/backend
    
    Branches:
        - frontend: FrontendAgent (if has frontend tech)
        - backend: BackendAgent (if has backend tech)
    
    Example::
    
        # Returns:
        # [Send("frontend", state), Send("backend", state)]
    """
    architecture_output = state.get("architecture_output", {})
    tech_stack = architecture_output.get("tech_stack", {})
    sends = []
    
    # Frontend if specified
    if tech_stack.get("frontend"):
        sends.append(Send("frontend", state))
    
    # Backend if specified
    if tech_stack.get("backend"):
        sends.append(Send("backend", state))
    
    # If nothing specified, do both (safe default)
    if not sends:
        sends = [Send("frontend", state), Send("backend", state)]
    
    return sends


def route_after_codegen(state: dict[str, Any]) -> Literal["review", "skip"]:
    """
    Route after code generation phase.
    
    Determines whether to proceed to review or skip it based on
    code generation results.
    
    Args:
        state: Current pipeline state
    
    Returns:
        - "review": Proceed to ReviewAgent
        - "skip": Skip review (no code generated)
    """
    agent_outputs = state.get("agent_outputs", {})
    
    # Check if any code was generated
    has_frontend = bool(agent_outputs.get("frontend", {}).get("generated_code"))
    has_backend = bool(agent_outputs.get("backend", {}).get("generated_code"))
    
    if has_frontend or has_backend:
        return "review"
    
    return "skip"


def route_after_testing(state: dict[str, Any]) -> Literal["audit", "repair", "skip"]:
    """
    Route after testing phase.
    
    Determines next step based on test results.
    
    Args:
        state: Current pipeline state
    
    Returns:
        - "audit": Tests passed, proceed to audit
        - "repair": Tests failed, go back to repair
        - "skip": No tests run
    """
    testing_output = state.get("testing_output", {})
    test_status = testing_output.get("status", "unknown")
    
    if test_status == "passed":
        return "audit"
    elif test_status == "failed":
        return "repair"
    else:
        return "skip"


def route_after_audit(state: dict[str, Any]) -> Literal["deploy", "repair", "skip"]:
    """
    Route after audit phase.
    
    Determines whether to deploy, repair, or skip based on audit results.
    
    Args:
        state: Current pipeline state
    
    Returns:
        - "deploy": Audit passed, ready to deploy
        - "repair": Critical issues found, need repair
        - "skip": Audit was skipped or inconclusive
    """
    audit_output = state.get("audit_output", {})
    critical_issues = audit_output.get("critical_issues", [])
    
    if not audit_output:
        return "skip"
    
    if critical_issues:
        return "repair"
    
    return "deploy"


# Sync barrier node functions (for fan-in after parallel execution)

def sync_precode_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    Sync barrier after pre-code parallel execution.
    
    This node waits for all parallel branches (architecture, seo, content,
    integration) to complete before proceeding.
    
    Args:
        state: Current pipeline state with parallel results
    
    Returns:
        Updated state with merged results
    
    Example::
    
        # After parallel execution, agent_outputs contains:
        # {
        #     "architecture": {...},
        #     "seo": {...},
        #     "content": {...}
        # }
        
        # Sync node validates all expected outputs are present
    """
    agent_outputs = state.get("agent_outputs", {})
    execution_plan = state.get("execution_plan", {})
    
    # Validate expected outputs are present
    expected = ["architecture"]
    if execution_plan.get("needs_seo"):
        expected.append("seo")
    if execution_plan.get("needs_content"):
        expected.append("content")
    if execution_plan.get("needs_integration"):
        expected.append("integration")
    
    missing = [agent for agent in expected if agent not in agent_outputs]
    if missing:
        errors = state.get("errors", [])
        errors.append(f"Missing outputs from: {', '.join(missing)}")
        state["errors"] = errors
    
    # Mark phase complete
    phases_completed = state.get("phases_completed", [])
    phases_completed.append("precode")
    state["phases_completed"] = phases_completed
    
    return state


def sync_codegen_node(state: dict[str, Any]) -> dict[str, Any]:
    """
    Sync barrier after code generation parallel execution.
    
    This node waits for frontend and backend agents to complete
    before proceeding to next phase.
    
    Args:
        state: Current pipeline state
    
    Returns:
        Updated state with validation
    """
    agent_outputs = state.get("agent_outputs", {})
    
    # Validate at least one code generation completed
    has_frontend = "frontend" in agent_outputs
    has_backend = "backend" in agent_outputs
    
    if not (has_frontend or has_backend):
        errors = state.get("errors", [])
        errors.append("No code generated by frontend or backend agents")
        state["errors"] = errors
    
    # Mark phase complete
    phases_completed = state.get("phases_completed", [])
    phases_completed.append("codegen")
    state["phases_completed"] = phases_completed
    
    return state
