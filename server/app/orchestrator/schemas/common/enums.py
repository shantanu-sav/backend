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
    """
    HITL-aware pipeline lifecycle states.

    State machine::

        INIT ─→ PLANNING ─→ GENERATING ─→ INTEGRATING ─→ VALIDATING ─→ DONE
                    │             │                          │            │
                    ▼             ▼                          ▼            ▼
                  PAUSED        PAUSED                     PAUSED      UPDATING ─→ DONE
                    │                                        │                     │
                    ▼                                        ▼                   FAILED
                 RESUMING ──→ PLANNING / GENERATING / INTEGRATING / VALIDATING

        Any active state ──→ FAILED
        FAILED is terminal
    """
    # Lifecycle
    INIT         = "init"          # Session created, context initialized
    PLANNING     = "planning"      # Intent + Design agents executing
    PAUSED       = "paused"        # HITL interrupt — awaiting human input, worker released
    RESUMING     = "resuming"      # Loading checkpoint, re-running agent or continuing DAG
    GENERATING   = "generating"    # Parallel code agents (Phase 3) executing
    INTEGRATING  = "integrating"   # Integration Agent wiring third-party services
    VALIDATING   = "validating"    # Testing → Repair → Deploy → Audit
    DONE         = "done"          # Live URL returned to user
    UPDATING     = "updating"      # Partial pipeline for conversational change
    FAILED       = "failed"        # Pipeline aborted with error details (terminal)
    CANCELLED    = "cancelled"     # User-initiated cancellation (terminal)
