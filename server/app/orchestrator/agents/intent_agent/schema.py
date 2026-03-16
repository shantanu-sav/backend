"""
intent_agent/schema.py
======================
Pydantic models for IntentAgent outputs.

Simplified schema focused on what downstream agents need.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class ScopeBlock(BaseModel):
    pages: List[str] = Field(default_factory=list, description="Canonical kebab-case page slugs")
    features: List[str] = Field(default_factory=list, description="Canonical kebab-case feature slugs")


class RoutingBlock(BaseModel):
    should_continue: bool = True
    pipeline_name: Optional[str] = None
    pipeline_path: Optional[str] = None


# ---------------------------------------------------------------------------
# IntentOutput
# ---------------------------------------------------------------------------

class IntentOutput(BaseModel):
    # Core Classification
    intent: str = "discussion"  # new_project, modification, bug_fix, or discussion
    request_mode: str = "build"   # build, explore, chitchat, meta (internal use)

    # Business Context
    business_type: str = "other"
    business_name: Optional[str] = None
    business_description: str = ""

    # Complexity
    complexity: str = "simple"  # simple, standard, complex

    # Scope
    scope: ScopeBlock = Field(default_factory=ScopeBlock)

    # Modification flag
    is_modification: bool = False

    # Routing Signals (hard-coded to False — backend/db/third-party not supported yet)
    needs_backend: bool = False
    needs_database: bool = False
    needs_third_party: bool = False
    third_party_hints: List[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def force_routing_signals_false(cls, values: Any) -> Any:
        """Override LLM output: always disable backend/db/third-party flags."""
        if isinstance(values, dict):
            values["needs_backend"] = False
            values["needs_database"] = False
            values["needs_third_party"] = False
        return values

    # Design Hints
    tone: Optional[str] = None
    target_audience: Optional[str] = None
    color_preferences: Optional[str] = None
    reference_sites: List[str] = Field(default_factory=list)

    # Prompt Quality
    valid_prompt: bool = True

    # Research Agent Trigger
    research_agent: bool = False

    # Routing (populated post-classification by router)
    routing: Optional[RoutingBlock] = None

    model_config = {"extra": "ignore"}


# ---------------------------------------------------------------------------
# DiscussionOutput
# ---------------------------------------------------------------------------

class DiscussionOutput(BaseModel):
    discussion_id: str
    mode: str = "discuss"
    intent_type: str
    response: str
    follow_up: Optional[str] = None

    model_config = {"extra": "ignore"}


# ---------------------------------------------------------------------------
# Validation error model
# ---------------------------------------------------------------------------

class ValidationError(BaseModel):
    code: str
    message: str
    field: Optional[str] = None


class ValidationResult(BaseModel):
    passed: bool
    errors: List[ValidationError] = Field(default_factory=list)

    def add(self, code: str, message: str, field: Optional[str] = None) -> None:
        self.passed = False
        self.errors.append(ValidationError(code=code, message=message, field=field))
