"""
LangGraph State Definition
===========================

TypedDict that defines the state passed through the LangGraph pipeline.

LangGraph requires a TypedDict with optional reducer annotations for
concurrent writes to the same key.
"""

from __future__ import annotations

from typing import Any, Annotated
from typing_extensions import TypedDict
import operator


def _merge_agent_outputs(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """
    Merge agent outputs from parallel nodes.
    
    Each agent writes to its own key, so simple dict merge is safe.
    """
    return {**left, **right}


class PipelineState(TypedDict, total=False):
    """
    State dictionary passed through the LangGraph pipeline.
    
    Required keys:
        session_id: Unique orchestrator session identifier
        project_uid: Project being worked on
        user_id: User who initiated the pipeline
        prompt: User's original prompt
    
    Optional keys:
        agent_outputs: Agent name → output dict (merged via _merge_agent_outputs)
        metadata: Arbitrary metadata dict
        errors: List of errors encountered (merged via operator.add)
        current_agent: Name of currently executing agent
        
    Routing fields (for conditional pipeline execution):
        intent: Intent classification from IntentAgent
        complexity: Project complexity (simple/standard/complex)
        execution_plan: Which phases to execute (full/partial)
        current_phase: Currently executing phase name
        phases_completed: List of completed phase names
        phases_skipped: List of skipped phase names
        
        architecture_output: Output from ArchitectureAgent (for routing decisions)
        integration_output: Output from IntegrationAgent
        testing_output: Output from testing phase
        audit_output: Output from AuditAgent
    
    HITL fields (for human-in-the-loop interrupts):
        pending_approval: Currently pending interrupt request dict
        user_messages: List of user responses to interrupts (reducer: append)
        interrupt_history: Complete lifecycle records of all interrupts (reducer: append)
    """
    
    # Required context
    session_id: str
    trace_id: str  # Trace ID for request tracking and debugging
    project_uid: str
    user_id: int
    prompt: str
    
    # Agent outputs (supports parallel writes with custom merger)
    agent_outputs: Annotated[dict[str, Any], _merge_agent_outputs]
    
    # Metadata and tracking
    metadata: dict[str, Any]
    errors: Annotated[list[str], operator.add]
    current_agent: str
    
    # Routing context (for conditional pipeline execution)
    intent: dict[str, Any]  # Intent classification output
    complexity: str  # simple/standard/complex
    execution_plan: dict[str, Any]  # Which phases to run
    current_phase: str  # Current phase name
    phases_completed: Annotated[list[str], operator.add]  # Completed phases
    phases_skipped: Annotated[list[str], operator.add]  # Skipped phases
    
    # Phase outputs (for routing decisions)
    architecture_output: dict[str, Any]
    integration_output: dict[str, Any]
    testing_output: dict[str, Any]
    audit_output: dict[str, Any]

    # Human-in-the-loop (HITL) fields
    pending_approval: dict[str, Any]
    """Currently pending interrupt request (empty dict = no pending interrupt)."""
    
    user_messages: Annotated[list[dict[str, Any]], operator.add]
    """User responses to HITL interrupts (appended via reducer)."""
    
    interrupt_history: Annotated[list[dict[str, Any]], operator.add]
    """Complete lifecycle records of all interrupts (appended via reducer)."""
