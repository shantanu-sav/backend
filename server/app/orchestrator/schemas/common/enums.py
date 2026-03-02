"""
State Enums
===========

All enum definitions for the orchestrator domain.
"""

from enum import Enum


class AgentStateEnum(str, Enum):
    """Lifecycle states of a single agent execution."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    SKIPPED = "skipped"


class PipelineStateEnum(str, Enum):
    """Overall pipeline lifecycle states."""
    CREATED = "created"
    RUNNING = "running"
    PAUSED = "paused"       # HITL interrupt — waiting for user input
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
