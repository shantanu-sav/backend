"""TODO 0.1 — Core Data Models.

PipelineState is the TypedDict flowing through LangGraph's StateGraph.
Session is the Postgres-backed model for long-lived conversation state.

#todo living in Redis Cache. with lazy loading from postgres

Note: PipelineState uses TypedDict (not Pydantic) because LangGraph requires
TypedDict for state schema. Pydantic models are used for the nested objects
that get serialized into the state channels.
"""

from __future__ import annotations

import operator
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class PipelineStatus(StrEnum):
    """Pipeline lifecycle status — stored in PipelineState['status']."""

    PLANNING = "planning"
    GENERATING = "generating"
    INTEGRATING = "integrating"
    VALIDATING = "validating"
    PAUSED = "paused"
    RESUMING = "resuming"
    UPDATING = "updating"
    DONE = "done"
    FAILED = "failed"


class SessionMode(StrEnum):
    """How the ContextAssembler should treat this execution."""

    FRESH_BUILD = "fresh_build"
    CONVERSATIONAL_UPDATE = "conversational_update"
    HITL_RERUN = "hitl_rerun"


# ---------------------------------------------------------------------------
# LangGraph State Reducers
# ---------------------------------------------------------------------------


def _last_value_wins(existing: Any, new: Any) -> Any:
    """Default reducer: new value replaces old. Used for agent output channels."""
    return new if new is not None else existing


def _merge_dict(existing: dict, new: dict) -> dict:
    """Merge reducer for dict channels: shallow merge, new keys override."""
    if not new:
        return existing
    merged = {**(existing or {}), **new}
    return merged


# ---------------------------------------------------------------------------
# PipelineState — The LangGraph TypedDict
# ---------------------------------------------------------------------------


class PipelineState(TypedDict, total=False):
    """Central state object flowing through the LangGraph StateGraph.

    Every node function reads from this and returns a partial dict update.
    LangGraph applies reducers per-channel to merge updates.

    Channels:
    - Identity fields (build_id, session_id): set once at graph start
    - Status: updated by every node
    - Agent output channels: each set by its corresponding node function
    - errors: append-only via operator.add reducer
    - hitl_state / hitl_config: managed by HITL checkpoint nodes
    - Timestamps: updated at lifecycle boundaries
    """

    # --- Identity (set at graph.invoke()) ---
    build_id: str
    session_id: str
    user_id: str

    # --- Lifecycle ---
    status: str  # PipelineStatus value
    current_phase: str  # Human-readable phase name for UI
    session_mode: str  # SessionMode value

    # --- Plan & Context ---
    build_plan: dict  # Serialized BuildPlan
    session_summary: str  # Compressed conversation history
    recent_messages: list[dict]  # Last N messages [{role, content}]

    # --- Agent Output Channels ---
    # Each agent node sets its channel. Downstream agents read upstream channels.
    intent_output: dict
    architecture_output: dict
    seo_output: dict
    content_output: dict
    database_output: dict
    frontend_output: dict
    backend_output: dict
    integration_output: dict
    testing_output: dict
    repair_output: dict
    deployment_output: dict
    audit_output: dict

    # --- HITL ---
    hitl_config: dict  # Serialized HITLConfig
    hitl_state: dict  # Serialized HITLState

    # --- Error Log (append-only) ---
    errors: Annotated[list, operator.add]

    # --- Update Mode ---
    site_snapshot_id: str | None
    change_request: dict | None  # From Change Analyzer
    affected_files: dict | None  # File paths → contents for update

    # --- Timestamps ---
    created_at: str  # ISO format datetime strings for JSON serialization
    started_at: str | None
    paused_at: str | None
    completed_at: str | None


# ---------------------------------------------------------------------------
# Agent Output Channel Names — for programmatic access
# ---------------------------------------------------------------------------

AGENT_OUTPUT_CHANNELS: dict[str, str] = {
    "intent": "intent_output",
    "architecture": "architecture_output",
    "seo": "seo_output",
    "content": "content_output",
    "database": "database_output",
    "frontend": "frontend_output",
    "backend": "backend_output",
    "integration": "integration_output",
    "testing": "testing_output",
    "repair": "repair_output",
    "deployment": "deployment_output",
    "audit": "audit_output",
}

# Agents whose output channels feed into which downstream agents
AGENT_DEPENDENCIES: dict[str, list[str]] = {
    "intent": [],
    "architecture": ["intent"],
    "seo": ["intent", "architecture"],
    "content": ["architecture", "seo"],
    "database": ["intent", "architecture"],
    "frontend": ["architecture", "seo", "content", "database"],
    "backend": ["architecture", "database"],
    "integration": ["frontend", "backend"],
    "testing": ["frontend", "backend", "integration"],
    "repair": ["testing"],
    "deployment": ["testing"],
    "audit": ["deployment"],
}


# ---------------------------------------------------------------------------
# Helper: Create initial PipelineState
# ---------------------------------------------------------------------------


def create_initial_state(
    build_id: str,
    session_id: str,
    user_id: str,
    build_plan: dict,
    hitl_config: dict,
    session_summary: str = "",
    recent_messages: list[dict] | None = None,
    session_mode: str = SessionMode.FRESH_BUILD,
) -> PipelineState:
    """Create a fully-initialized PipelineState for graph.invoke().

    This is the entry point — called by the full_build Celery task.
    """
    now = datetime.utcnow().isoformat()
    return PipelineState(
        build_id=build_id,
        session_id=session_id,
        user_id=user_id,
        status=PipelineStatus.PLANNING,
        current_phase="initializing",
        session_mode=session_mode,
        build_plan=build_plan,
        session_summary=session_summary,
        recent_messages=recent_messages or [],
        intent_output={},
        architecture_output={},
        seo_output={},
        content_output={},
        database_output={},
        frontend_output={},
        backend_output={},
        integration_output={},
        testing_output={},
        repair_output={},
        deployment_output={},
        audit_output={},
        hitl_config=hitl_config,
        hitl_state={"checkpoint": None, "round": 0, "history": []},
        errors=[],
        site_snapshot_id=None,
        change_request=None,
        affected_files=None,
        created_at=now,
        started_at=now,
        paused_at=None,
        completed_at=None,
    )


# ---------------------------------------------------------------------------
# Session — Postgres Model (Pydantic for serialization, actual ORM in Phase 5)
# ---------------------------------------------------------------------------


class SessionMessage(BaseModel):
    """A single message in the session conversation."""

    role: str = Field(..., description="user | assistant | system")
    content: str
    timestamp: datetime


class Session(BaseModel):
    """Long-lived session model — persisted in Postgres.

    Spans the full lifecycle: discussion → build → updates.
    The actual SQLAlchemy/Tortoise ORM model will mirror this in Phase 5.
    """

    session_id: str
    user_id: str
    status: str = Field(default="discussing", description="discussing | planning | building | paused | done | failed")
    messages: list[SessionMessage] = Field(default_factory=list)
    build_plan: dict | None = Field(default=None, description="Serialized BuildPlan")
    plan_version: int = Field(default=0, ge=0)
    current_build_id: str | None = None
    site_snapshot: dict | None = Field(default=None, description="Latest site snapshot metadata")
    pending_approval: dict | None = Field(default=None, description="Serialized ApprovalRequest if paused")
    approval_timeout: datetime | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    #jobs
    # jobs: list[dict] = Field(default_factory=list)
