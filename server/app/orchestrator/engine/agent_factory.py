"""
Agent Factory
=============

Simple, type-safe factory for managing agents.

Design:
    - Register agent classes at startup
    - Lazy instantiation (create on first use)
    - Singleton pattern (one instance per agent)
    - Type-safe resolution

Usage::

    from app.orchestrator.engine import agent_factory
    
    # At startup
    agent_factory.register("intent_agent", IntentAgent)
    
    # At runtime
    agent = agent_factory.get("intent_agent")
"""

from __future__ import annotations

from typing import Dict, List, Type, TYPE_CHECKING

from ..utils.trace import TraceContextLogger

if TYPE_CHECKING:
    from ..agents.base_agent import BaseAgent

logger = TraceContextLogger(__name__)


class AgentFactory:
    """
    Simple factory for creating and managing agent instances.
    
    Agents are created lazily (on first access) and cached for reuse.
    """

    def __init__(self) -> None:
        self._classes: Dict[str, Type["BaseAgent"]] = {}
        self._instances: Dict[str, "BaseAgent"] = {}

    def register(self, name: str, agent_class: Type["BaseAgent"]) -> None:
        """
        Register an agent class.

        Args:
            name: Agent name (must match agent.name property)
            agent_class: The agent class (not an instance)
        """
        self._classes[name] = agent_class
        logger.info(f"Agent class registered: {name}")

    def get(self, name: str) -> "BaseAgent":
        """
        Get an agent instance by name.
        
        Creates the instance on first access and caches it.
        
        Args:
            name: Agent name
            
        Returns:
            Agent instance
            
        Raises:
            ValueError: If agent not found
        """
        # Return cached instance if exists
        if name in self._instances:
            return self._instances[name]
        
        # Get class and create instance
        agent_class = self._classes.get(name)
        if not agent_class:
            available = list(self._classes.keys())
            raise ValueError(
                f"Agent '{name}' not found. Available: {available}"
            )
        
        # Create and cache instance
        instance = agent_class()
        self._instances[name] = instance
        logger.debug(f"Agent instance created: {name}")
        
        return instance

    def validate_agents(self, agent_names: List[str]) -> List["BaseAgent"]:
        """
        Validate that all named agents exist and return their instances.
        
        Args:
            agent_names: List of agent names to validate and instantiate
            
        Returns:
            List of agent instances in same order
            
        Raises:
            ValueError: If any agent not found in the registry
        """
        agents = []
        for name in agent_names:
            agent = self.get(name)
            agents.append(agent)
        return agents

    def list_available(self) -> List[str]:
        """Return list of all registered agent names."""
        return list(self._classes.keys())

    def has_agent(self, name: str) -> bool:
        """Check if an agent is registered."""
        return name in self._classes

    @property
    def count(self) -> int:
        """Number of registered agents."""
        return len(self._classes)

    def reset(self) -> None:
        """
        Clear all cached instances.
        
        Useful for testing. Does NOT clear registered classes.
        """
        self._instances.clear()
        logger.debug("Agent instances cleared")


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
agent_factory = AgentFactory()
