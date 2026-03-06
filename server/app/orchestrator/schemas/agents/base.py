"""
Base Agent Schemas
==================

Base classes for all agent-specific input/output schemas.

Usage:
    class MyAgentInput(AgentInputBase):
        prompt: str
        previous_output: dict
    
    class MyAgentOutput(AgentOutputBase):
        result: str
        files: list[str]
"""

from __future__ import annotations

from typing import Any, Dict
from pydantic import BaseModel, Field


class AgentInputBase(BaseModel):
    """
    Base class for all agent input schemas.
    
    Subclass this when defining what your agent needs to run.
    
    Example:
        class IntentAgentInput(AgentInputBase):
            prompt: str = Field(..., description="User's raw prompt")
            conversation_history: list[dict] = Field(default_factory=list)
    """
    
    class Config:
        extra = "allow"  # Allow extra fields for flexibility


class AgentOutputBase(BaseModel):
    """
    Base class for all agent output schemas.
    
    Subclass this when defining what your agent produces.
    
    Example:
        class IntentAgentOutput(AgentOutputBase):
            intent_type: str
            features: list[str]
            complexity_score: float
    """
    
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Optional metadata (model used, tokens, duration, etc.)"
    )
    
    class Config:
        extra = "forbid"  # Strict - no unexpected fields in output
