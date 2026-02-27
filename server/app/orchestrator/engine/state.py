"""
State definitions and valid transitions for agents and pipelines.

The state machine is intentionally simple — we favour clarity over flexibility.
If you need branching / conditional flows, compose at the pipeline config level
rather than adding new states here.
"""

from __future__ import annotations

import logging
from typing import Dict, FrozenSet

from ..schemas import AgentStateEnum, PipelineStateEnum

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Agent state transitions
# ---------------------------------------------------------------------------

# Map each state to the set of states it can legally transition to.
AGENT_TRANSITIONS: Dict[AgentStateEnum, FrozenSet[AgentStateEnum]] = {
    AgentStateEnum.PENDING:   frozenset({AgentStateEnum.RUNNING, AgentStateEnum.SKIPPED}),
    AgentStateEnum.RUNNING:   frozenset({AgentStateEnum.COMPLETED, AgentStateEnum.FAILED, AgentStateEnum.TIMED_OUT}),
    AgentStateEnum.COMPLETED: frozenset(),  # terminal
    AgentStateEnum.FAILED:    frozenset(),  # terminal
    AgentStateEnum.TIMED_OUT: frozenset(),  # terminal
    AgentStateEnum.SKIPPED:   frozenset(),  # terminal
}


def validate_agent_transition(current: AgentStateEnum, target: AgentStateEnum) -> bool:
    """Return True if the transition is legal."""
    allowed = AGENT_TRANSITIONS.get(current, frozenset())
    is_valid = target in allowed
    if not is_valid:
        logger.warning(f"Invalid agent state transition: {current.value} -> {target.value}")
    return is_valid


# ---------------------------------------------------------------------------
# Pipeline state transitions
# ---------------------------------------------------------------------------

PIPELINE_TRANSITIONS: Dict[PipelineStateEnum, FrozenSet[PipelineStateEnum]] = {
    PipelineStateEnum.CREATED:   frozenset({PipelineStateEnum.RUNNING, PipelineStateEnum.CANCELLED}),
    PipelineStateEnum.RUNNING:   frozenset({PipelineStateEnum.COMPLETED, PipelineStateEnum.FAILED, PipelineStateEnum.CANCELLED, PipelineStateEnum.PAUSED}),
    PipelineStateEnum.PAUSED:    frozenset({PipelineStateEnum.RUNNING, PipelineStateEnum.FAILED, PipelineStateEnum.CANCELLED}),
    PipelineStateEnum.COMPLETED: frozenset(),  # terminal
    PipelineStateEnum.FAILED:    frozenset(),  # terminal
    PipelineStateEnum.CANCELLED: frozenset(),  # terminal
}


def validate_pipeline_transition(current: PipelineStateEnum, target: PipelineStateEnum) -> bool:
    allowed = PIPELINE_TRANSITIONS.get(current, frozenset())
    is_valid = target in allowed
    if not is_valid:
        logger.warning(f"Invalid pipeline state transition: {current.value} -> {target.value}")
    return is_valid


# ---------------------------------------------------------------------------
# In-memory state tracker (per pipeline run)
# ---------------------------------------------------------------------------

class AgentState:
    """
    Tracks a single agent's state within a pipeline run.
    """

    __slots__ = ("name", "state")

    def __init__(self, name: str) -> None:
        self.name = name
        self.state = AgentStateEnum.PENDING

    def transition(self, target: AgentStateEnum) -> bool:
        if validate_agent_transition(self.state, target):
            logger.debug(f"Agent '{self.name}': {self.state.value} -> {target.value}")
            self.state = target
            return True
        return False

    @property
    def is_terminal(self) -> bool:
        return len(AGENT_TRANSITIONS.get(self.state, frozenset())) == 0


class PipelineState:
    """
    Tracks the overall pipeline state.
    """

    __slots__ = ("state",)

    def __init__(self) -> None:
        self.state = PipelineStateEnum.CREATED

    def transition(self, target: PipelineStateEnum) -> bool:
        if validate_pipeline_transition(self.state, target):
            logger.debug(f"Pipeline: {self.state.value} -> {target.value}")
            self.state = target
            return True
        return False

    @property
    def is_terminal(self) -> bool:
        return len(PIPELINE_TRANSITIONS.get(self.state, frozenset())) == 0
