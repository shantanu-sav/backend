"""
Agent Registry
==============

Central catalog of all available agents.

Design:
    - Agents register at application startup (import-time or explicit call).
    - The orchestrator queries the registry to resolve a pipeline config
      (list of agent names) into concrete BaseAgent instances.
    - Agents can be enabled/disabled at runtime without restarting.

Thread-safety:
    Registration is expected to happen at startup (single-threaded import phase).
    Runtime reads are safe from async coroutines on a single event-loop.

Example::

    from app.orchestrator.registry import agent_registry
    from app.orchestrator.agents.intent_agent import IntentAgent

    # At startup
    agent_registry.register(IntentAgent())

    # At pipeline execution time
    agent = agent_registry.get("intent_agent")
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from ..agents.base_agent import BaseAgent

from ..schemas.orchestrator_schemas import AgentRegistration

logger = logging.getLogger(__name__)


class AgentRegistry:
    """
    In-memory registry mapping agent names to BaseAgent instances.
    """

    def __init__(self) -> None:
        self._agents: Dict[str, "BaseAgent"] = {}
        self._metadata: Dict[str, AgentRegistration] = {}

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, agent: "BaseAgent") -> None:
        """
        Register an agent instance.

        The agent's ``name`` attribute must be unique.  Re-registering the
        same name silently replaces the old instance (hot-reload friendly).
        """
        name = agent.name
        meta = AgentRegistration(
            name=name,
            description=agent.description,
            version=agent.version,
            timeout_seconds=agent.timeout_seconds,
            enabled=True,
            config=agent.agent_config,
        )
        self._agents[name] = agent
        self._metadata[name] = meta
        logger.info(
            f"Agent registered: {name} v{agent.version} "
            f"(timeout={agent.timeout_seconds}s)"
        )

    def unregister(self, name: str) -> bool:
        """Remove an agent.  Returns True if it existed."""
        removed = self._agents.pop(name, None) is not None
        self._metadata.pop(name, None)
        if removed:
            logger.info(f"Agent unregistered: {name}")
        return removed

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def get(self, name: str) -> Optional["BaseAgent"]:
        """Return the agent instance, or None if not found / disabled."""
        meta = self._metadata.get(name)
        if meta and not meta.enabled:
            logger.debug(f"Agent '{name}' is disabled")
            return None
        return self._agents.get(name)

    def get_metadata(self, name: str) -> Optional[AgentRegistration]:
        return self._metadata.get(name)

    def list_agents(self) -> List[AgentRegistration]:
        """Return metadata for all registered agents."""
        return list(self._metadata.values())

    def list_enabled(self) -> List[str]:
        """Return names of all enabled agents."""
        return [
            name for name, meta in self._metadata.items() if meta.enabled
        ]

    def resolve_pipeline(self, agent_names: List[str]) -> List["BaseAgent"]:
        """
        Resolve an ordered list of agent names into agent instances.

        Raises:
            ValueError: if any agent name is not found or disabled.
        """
        agents: List["BaseAgent"] = []
        for name in agent_names:
            agent = self.get(name)
            if agent is None:
                raise ValueError(
                    f"Agent '{name}' not found or disabled. "
                    f"Available: {self.list_enabled()}"
                )
            agents.append(agent)
        return agents

    # ------------------------------------------------------------------
    # Runtime control
    # ------------------------------------------------------------------

    def enable(self, name: str) -> bool:
        meta = self._metadata.get(name)
        if meta:
            meta.enabled = True
            logger.info(f"Agent enabled: {name}")
            return True
        return False

    def disable(self, name: str) -> bool:
        meta = self._metadata.get(name)
        if meta:
            meta.enabled = False
            logger.info(f"Agent disabled: {name}")
            return True
        return False

    @property
    def count(self) -> int:
        return len(self._agents)


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
agent_registry = AgentRegistry()
