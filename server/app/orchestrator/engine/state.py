"""
State definitions and valid transitions for agents and pipelines.

Pipeline states follow the HITL State Machine Extension::

    INIT → PLANNING → GENERATING → INTEGRATING → VALIDATING → DONE
               ↓           ↓                          ↓         ↓
            PAUSED       PAUSED                     PAUSED    UPDATING → DONE
               ↓                                      ↓                  ↓
           RESUMING → PLANNING / GENERATING / INTEGRATING / VALIDATING FAILED

    Any active state → FAILED
    FAILED / CANCELLED are terminal

Agent states are separate — they track individual agent execution lifecycle.
If you need branching / conditional flows, compose at the pipeline config level
rather than adding new states here.
"""

from __future__ import annotations

from typing import Dict, FrozenSet

from ..schemas import AgentStateEnum, PipelineStateEnum
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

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
    # INIT → PLANNING (only forward path)
    PipelineStateEnum.INIT:         frozenset({PipelineStateEnum.PLANNING}),

    # PLANNING → GENERATING (normal), PAUSED (HITL), FAILED
    PipelineStateEnum.PLANNING:     frozenset({PipelineStateEnum.GENERATING, PipelineStateEnum.PAUSED, PipelineStateEnum.FAILED}),

    # PAUSED → RESUMING (user responds), FAILED (timeout / cancel)
    PipelineStateEnum.PAUSED:       frozenset({PipelineStateEnum.RESUMING, PipelineStateEnum.FAILED, PipelineStateEnum.CANCELLED}),

    # RESUMING → any active phase it left off at
    PipelineStateEnum.RESUMING:     frozenset({PipelineStateEnum.PLANNING, PipelineStateEnum.GENERATING, PipelineStateEnum.INTEGRATING, PipelineStateEnum.VALIDATING}),

    # GENERATING → INTEGRATING (normal), PAUSED (HITL), FAILED
    PipelineStateEnum.GENERATING:   frozenset({PipelineStateEnum.INTEGRATING, PipelineStateEnum.PAUSED, PipelineStateEnum.FAILED}),

    # INTEGRATING → VALIDATING (normal), FAILED
    PipelineStateEnum.INTEGRATING:  frozenset({PipelineStateEnum.VALIDATING, PipelineStateEnum.FAILED}),

    # VALIDATING → DONE (normal), PAUSED (HITL), FAILED
    PipelineStateEnum.VALIDATING:   frozenset({PipelineStateEnum.DONE, PipelineStateEnum.PAUSED, PipelineStateEnum.FAILED}),

    # DONE → UPDATING (user sends conversational change)
    PipelineStateEnum.DONE:         frozenset({PipelineStateEnum.UPDATING}),

    # UPDATING → DONE (change applied), FAILED
    PipelineStateEnum.UPDATING:     frozenset({PipelineStateEnum.DONE, PipelineStateEnum.FAILED}),

    # Terminal states
    PipelineStateEnum.FAILED:       frozenset(),
    PipelineStateEnum.CANCELLED:    frozenset(),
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
        self.state = PipelineStateEnum.INIT

    def transition(self, target: PipelineStateEnum) -> bool:
        if validate_pipeline_transition(self.state, target):
            logger.debug(f"Pipeline: {self.state.value} -> {target.value}")
            self.state = target
            return True
        return False

    @property
    def is_terminal(self) -> bool:
        return len(PIPELINE_TRANSITIONS.get(self.state, frozenset())) == 0
