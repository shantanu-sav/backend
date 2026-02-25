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
    """
    
    # Required context
    session_id: str
    project_uid: str
    user_id: int
    prompt: str
    
    # Agent outputs (supports parallel writes with custom merger)
    agent_outputs: Annotated[dict[str, Any], _merge_agent_outputs]
    
    # Metadata and tracking
    metadata: dict[str, Any]
    errors: Annotated[list[str], operator.add]
    current_agent: str
