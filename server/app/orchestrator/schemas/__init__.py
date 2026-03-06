"""
Pydantic Schemas for the Orchestrator Domain
=============================================

Organized schema package with clear separation:
    - common/            - Shared enums and core agent schemas
    - pipeline/          - Pipeline configuration and results
    - session/           - Session/API schemas
    - agents/            - Agent-specific input/output schemas (one file per agent)
"""

# Common schemas (enums + core agent wrappers)
from .common import AgentStateEnum, PipelineStateEnum, AgentRegistration, AgentResult

# Pipeline schemas
from .pipeline import PipelineStep, PipelineConfig, PipelineResult

# Session/API schemas
from .session import (
    OrchestratorSessionCreate,
    OrchestratorSessionResponse,
    OrchestratorStatusResponse,
)

# Agent-specific schemas (base classes available, specific agents added as implemented)
from .agents import AgentInputBase, AgentOutputBase

__all__ = [
    # Enums
    "AgentStateEnum",
    "PipelineStateEnum",
    
    # Core agent schemas
    "AgentRegistration",
    "AgentResult",
    
    # Pipeline
    "PipelineStep",
    "PipelineConfig",
    "PipelineResult",
    
    # Session
    "OrchestratorSessionCreate",
    "OrchestratorSessionResponse",
    "OrchestratorStatusResponse",
    
    # Agent-specific base classes
    "AgentInputBase",
    "AgentOutputBase",
]
