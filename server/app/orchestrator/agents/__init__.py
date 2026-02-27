"""
Agent Implementations
=====================

Every agent lives in its own sub-package under this directory.

To add a new agent:
    1. Create a folder:  agents/my_new_agent/
    2. Add __init__.py and agent.py
    3. Subclass BaseAgent and implement execute()
    4. Add it to register_all_agents() below
    5. The orchestrator will pick it up automatically based on pipeline config.

See AGENT_DEVELOPMENT_GUIDE.md for the full developer guide.

Available agents:
    - IntentAgent: Parses user prompts into structured intent (proof-of-concept)
    - FrontendAgent: Builds the Next.js frontend inside an E2B sandbox
"""

from .base_agent import BaseAgent


def register_all_agents() -> None:
    """
    Register every agent with the global registry.

    Called once at application startup.  When you create a new agent,
    add an import + register() call here.
    """
    from app.orchestrator.engine.agent_registry import agent_registry
    from .intent_agent import IntentAgent
    from .frontend_agent import FrontendAgent

    # ── Register agents here ────────────────────────────────
    agent_registry.register(IntentAgent())
    agent_registry.register(FrontendAgent())
    # agent_registry.register(CodeGenAgent())     # TODO: future
    # agent_registry.register(DeployAgent())      # TODO: future


__all__ = ["BaseAgent", "register_all_agents"]
