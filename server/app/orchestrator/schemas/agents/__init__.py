"""
Agent-Specific Schemas
======================

This package contains input/output schemas for individual agents.
Each agent should have its own file: {agent_name}_schemas.py

Structure:
    base.py               - Base classes for all agent schemas
    intent_schemas.py     - IntentAgent input/output (when implemented)
    architecture_schemas.py - ArchitectureAgent input/output (when implemented)
    code_schemas.py       - CodeAgent input/output (when implemented)
    ...

Usage:
    from app.orchestrator.schemas.agents import IntentAgentInput, IntentAgentOutput
    
    # In agent implementation
    output = IntentAgentOutput(intent_type="website", features=[...])
    return output.model_dump()
"""

from .base import AgentInputBase, AgentOutputBase

# When agents are implemented, import their schemas here:
# from .intent_schemas import IntentAgentInput, IntentAgentOutput
# from .architecture_schemas import ArchitectureAgentInput, ArchitectureAgentOutput

__all__ = [
    # Base classes
    "AgentInputBase",
    "AgentOutputBase",
    
    # Agent-specific schemas (add as implemented)
    # "IntentAgentInput",
    # "IntentAgentOutput",
]
