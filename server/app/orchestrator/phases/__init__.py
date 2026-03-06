"""
Orchestrator Phase Management
==============================

Manages context flow and state across agent execution phases.

Exports:
    - AgentPhase: Phase definitions for orchestrator agents
    - PhaseContextManager: Context management between phases
    - PhaseMetadata: Phase execution tracking
    - phase_context_manager: Singleton instance
"""

from .phase_definitions import AgentPhase
from .phase_context_manager import PhaseContextManager, phase_context_manager
from .phase_metadata import PhaseMetadata

__all__ = [
    "AgentPhase",
    "PhaseContextManager",
    "PhaseMetadata",
    "phase_context_manager",
]
