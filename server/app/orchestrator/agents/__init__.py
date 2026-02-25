"""
Agent Implementations
=====================

Every agent lives in its own sub-package under this directory.

To add a new agent:
    1. Create a folder:  agents/my_new_agent/
    2. Add __init__.py and agent.py
    3. Subclass BaseAgent and implement build_graph()
    4. Add it to setup_agents() below
    5. The orchestrator will pick it up automatically based on pipeline config.

See AGENT_DEVELOPMENT_GUIDE.md for the full developer guide.

**Available agents:**
    - *(None implemented yet - see AGENT_DEVELOPMENT_GUIDE.md for how to create one)*
"""

from .base_agent import BaseAgent, AgentType
from ..engine.agent_factory import agent_factory


def setup_agents() -> None:
    """
    Register all agent classes at startup.

    Called once at application startup. When you create a new agent,
    add an import + register() call here.
    
    Simple and type-safe - register classes, not instances.
    """
    # from .my_agent import MyAgent              # TODO: implement your first agent
    # from .another_agent import AnotherAgent    # TODO: implement more agents

    # ── Register agent classes here ─────────────────────────
    # agent_factory.register("my_agent", MyAgent)           # Uncomment when implemented
    # agent_factory.register("another_agent", AnotherAgent) # Uncomment when ready
    pass  # No agents implemented yet


__all__ = ["BaseAgent", "AgentType", "agent_factory", "setup_agents"]
