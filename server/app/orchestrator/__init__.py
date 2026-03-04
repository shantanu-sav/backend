"""
Orchestrator Module
===================

AI agent orchestration system for Vibe Builder.

Key Components:
- Agents: Individual AI agents for specific tasks
- Pipelines: Multi-agent workflows
- Phases: Context management between agent phases
- Engine: Orchestration execution engine
- Services: Supporting services and utilities

Exports:
- phase_context_manager: Singleton for phase context management
- AgentPhase: Phase definitions
"""

# Phase management (new)
from .phases import (
    phase_context_manager,
    AgentPhase,
    PhaseContextManager,
    PhaseMetadata,
)

__all__ = [
    # Phase Management
    "phase_context_manager",
    "AgentPhase",
    "PhaseContextManager",
    "PhaseMetadata",
]
