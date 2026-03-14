"""Orchestrator execution engine — LangGraph-powered pipeline execution."""

# Import lightweight modules eagerly (no heavy dependency chains)
from .state import AgentState, PipelineState
from .timeout import TimeoutEnforcer
from .session_manager import OrchestratorSessionManager, orchestrator_session_manager
from .graph_state import PipelineState as GraphPipelineState
from .agent_factory import AgentFactory, agent_factory
from .checkpointer import (
    DualLayerCheckpointer,
    get_checkpointer,
    close_checkpointer,
    get_checkpoint_status,
)

# Lazy imports to break circular dependency:
#   agents/__init__ → engine/__init__ → orchestrator → graph_builder → context
# Orchestrator and GraphBuilder are imported on first access via __getattr__.


def __getattr__(name: str):
    if name == "Orchestrator":
        from .orchestrator import Orchestrator
        return Orchestrator
    if name == "GraphBuilder":
        from .graph_builder import GraphBuilder
        return GraphBuilder
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "Orchestrator",
    "AgentState",
    "PipelineState",
    "TimeoutEnforcer",
    "OrchestratorSessionManager",
    "orchestrator_session_manager",
    "GraphPipelineState",
    "GraphBuilder",
    "AgentFactory",
    "agent_factory",
    # Checkpointer (dual-layer: Redis L1 + PostgreSQL L2)
    "DualLayerCheckpointer",
    "get_checkpointer",
    "close_checkpointer",
    "get_checkpoint_status",
]
