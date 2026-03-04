"""TODO 0.2 — Context Envelope Model.

The ContextEnvelope is the ONLY input agents see. They never receive raw
conversation history or unstructured data. The ContextAssembler (Phase 1)
builds this per-agent from PipelineState.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RepairContext(BaseModel):
    """Context for the Repair agent — what failed and what was already tried."""

    test_errors: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Structured test failure details from Testing agent",
    )
    failed_files: list[str] = Field(
        default_factory=list,
        description="File paths that caused failures",
    )
    previous_attempts: int = Field(
        default=0,
        ge=0,
        description="How many repair attempts already made",
    )
    error_categories: list[str] = Field(
        default_factory=list,
        description="Categorized error types: build_error, type_error, lint_error, runtime_error",
    )


class ContextEnvelope(BaseModel):
    """Structured input every agent receives.

    Assembled by ContextAssembler from PipelineState + Session.
    Token-budgeted to ~10,000 tokens per envelope.

    Fields are populated based on:
    - Session mode: fresh_build | conversational_update | hitl_rerun
    - Agent tier: Tier 1 (Intent, SEO) | Tier 2 (Design, Content, DB) | Tier 3 (Frontend, Backend)
    """

    # Always present
    session_summary: str = Field(
        default="",
        description="Compressed conversation history (from SummaryGenerator)",
    )
    build_plan: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured requirements — serialized BuildPlan",
    )
    user_intent: str = Field(
        default="",
        description="Current user request / latest message",
    )

    # Upstream agent outputs (populated by ContextAssembler per-agent dependency)
    agent_inputs: dict[str, Any] = Field(
        default_factory=dict,
        description="Upstream agent outputs relevant to this agent. Keyed by agent name.",
    )

    # Optional — conversation context
    recent_messages: list[dict[str, str]] = Field(
        default_factory=list,
        description="Last N messages [{role, content}] — only for short conversations",
    )

    # Optional — update mode
    change_request: dict[str, Any] | None = Field(
        default=None,
        description="What to change (from Change Analyzer). Present only in update mode.",
    )
    affected_files: dict[str, str] | None = Field(
        default=None,
        description="Current file contents that need modification. Keyed by path.",
    )

    # Optional — HITL re-run
    hitl_feedback: str | None = Field(
        default=None,
        description="User feedback from checkpoint. Present only on re-run after request_changes.",
    )

    # Optional — Repair loop
    repair_context: RepairContext | None = Field(
        default=None,
        description="Previous errors and attempts. Present only for Repair agent.",
    )

    @property
    def is_update_mode(self) -> bool:
        return self.change_request is not None

    @property
    def is_rerun(self) -> bool:
        return self.hitl_feedback is not None

    @property
    def is_repair(self) -> bool:
        return self.repair_context is not None
