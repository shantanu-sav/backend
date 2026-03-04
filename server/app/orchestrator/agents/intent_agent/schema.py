"""
intent_agent/schema.py
======================
Pydantic models for IntentAgent outputs.

Two output types:
  - IntentOutput   : Build Mode — 60+ fields, drives full pipeline routing
  - DiscussionOutput: Discuss Mode — 4 fields, no pipeline triggered

"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class ScopeBlock(BaseModel):
    pages: List[str] = Field(..., description="Canonical kebab-case page slugs")
    features: List[str] = Field(default_factory=list)
    has_backend: bool = False
    has_database: bool = False
    has_auth: bool = False


class LocaleBlock(BaseModel):
    language_code: str = "en"
    country_code: Optional[str] = None
    currency: Optional[str] = None
    jurisdiction: Literal["gdpr", "hipaa", "ccpa", "lgpd", "pipeda", "none", "unknown"] = "unknown"
    rtl: bool = False


class ThirdPartyHints(BaseModel):
    confirmed: List[str] = Field(default_factory=list)
    uncertain: List[str] = Field(default_factory=list)


class ResearchAgentBlock(BaseModel):
    should_call: bool
    tier: Literal[1, 2, 3]
    reason: str


class MetadataBlock(BaseModel):
    used_project_memory: bool = False
    project_memory_age_days: Optional[int] = None
    used_conversation_history: bool = False
    history_turns_considered: int = 0
    is_returning_user: bool = False
    is_onboarding: bool = True
    is_high_frequency_session: bool = False
    session_risk_flag: Literal["normal", "elevated", "high"] = "normal"
    classification_delta: bool = False
    vocab_version: str = "1.0"
    processing_hints: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# IntentOutput — Build Mode
# ---------------------------------------------------------------------------

class IntentOutput(BaseModel):
    # ── Meta ──────────────────────────────────────────────────────────────
    schema_version: Literal["2.1"] = "2.1"
    vocab_version: Literal["1.0"] = "1.0"
    request_mode: Literal["build", "explore", "chitchat", "meta"] = "build"
    attempt_number: int = 1
    input_fingerprint: str = ""
    classification_id: str = ""
    debug_mode: bool = False
    reasoning_trace: Optional[str] = None

    # ── Core Classification ────────────────────────────────────────────────
    intent: Optional[Literal["new_project", "modification", "bug_fix"]] = None
    is_modification: bool = False
    is_bug_fix: bool = False
    is_resume_intent: bool = False
    multi_intent_detected: bool = False
    multi_intent_detail: Optional[str] = None

    # ── Business Context ──────────────────────────────────────────────────
    business_type: Literal[
        "ecommerce", "saas", "portfolio", "restaurant", "blog", "agency",
        "nonprofit", "event", "directory", "marketplace", "landing",
        "education", "healthcare", "realestate", "fitness", "other"
    ] = "other"
    business_type_raw: Optional[str] = None
    business_name: Optional[str] = None
    business_description: str = ""
    brand_maturity: Literal["none", "partial", "established"] = "none"

    # ── Complexity ────────────────────────────────────────────────────────
    project_complexity: Literal["simple", "standard", "complex"] = "simple"
    task_complexity: Literal["simple", "standard", "complex"] = "simple"
    upgrade_triggers: List[str] = Field(default_factory=list)

    # ── Scope ─────────────────────────────────────────────────────────────
    scope: ScopeBlock = Field(default_factory=lambda: ScopeBlock(pages=["home"]))
    scope_completeness: Literal["low", "medium", "high"] = "medium"
    negative_constraints: List[str] = Field(default_factory=list)
    resolved_dependencies: List[str] = Field(default_factory=list)
    expected_artifacts: List[str] = Field(default_factory=list)
    capability_gaps: List[str] = Field(default_factory=list)

    # ── Routing Signals ───────────────────────────────────────────────────
    needs_backend: bool = False
    needs_database: bool = False
    third_party_hints: ThirdPartyHints = Field(default_factory=ThirdPartyHints)
    dead_end_detected: bool = False
    dead_end_reason: Optional[str] = None

    # ── Migration & Data ──────────────────────────────────────────────────
    migration_detected: bool = False
    migration_source: Optional[str] = None
    has_existing_data: bool = False
    data_migration_hint: Optional[str] = None
    content_scale: Optional[Literal["small", "medium", "large"]] = None
    external_system_integrations: List[str] = Field(default_factory=list)

    # ── Locale & Market ───────────────────────────────────────────────────
    locale: LocaleBlock = Field(default_factory=LocaleBlock)
    compliance_flags: List[str] = Field(default_factory=list)
    accessibility_required: bool = False

    # ── Temporal & Team ───────────────────────────────────────────────────
    temporal_context: Optional[str] = None
    is_team_project: bool = False

    # ── Design Hints ──────────────────────────────────────────────────────
    tone: Optional[str] = None
    target_audience: Optional[str] = None
    color_preferences: Optional[str] = None
    reference_sites: List[str] = Field(default_factory=list)
    framework_preference: Optional[str] = None
    urgency: Optional[Literal["standard", "urgent"]] = None
    user_technical_level: Literal["beginner", "intermediate", "technical"] = "beginner"

    # ── Deployment ────────────────────────────────────────────────────────
    deployment_preference: Optional[str] = None
    environment_target: Literal["production", "staging", "prototype"] = "production"

    # ── Modification-Specific ─────────────────────────────────────────────
    modification_scope: Optional[Literal["frontend", "backend", "fullstack"]] = None
    affected_files_hint: List[str] = Field(default_factory=list)
    conflict_detected: bool = False
    conflict_resolution: Optional[str] = None
    rollback_risk: Optional[Literal["low", "medium", "high"]] = None
    rollback_reason: Optional[str] = None

    # ── File Estimates ────────────────────────────────────────────────────
    estimated_total_files: int = 0
    estimated_files_touched: int = 0

    # ── Confidence ────────────────────────────────────────────────────────
    confidence: float = 0.5
    low_confidence_fields: List[str] = Field(default_factory=list)
    ambiguity_reason: Optional[str] = None

    # ── Self-Consistency ──────────────────────────────────────────────────
    self_consistency_passed: bool = True
    self_consistency_issues: List[str] = Field(default_factory=list)

    # ── Prompt Enrichment ─────────────────────────────────────────────────
    prompt_enrichment_applied: bool = False
    prompt_enrichment_detail: Optional[str] = None
    relative_language_resolved: bool = False

    # ── Research Agent Trigger ────────────────────────────────────────────
    research_agent: ResearchAgentBlock = Field(
        default_factory=lambda: ResearchAgentBlock(
            should_call=False, tier=3, reason="Default — not evaluated"
        )
    )

    # ── Pipeline Control ──────────────────────────────────────────────────
    reclassification_allowed: bool = True

    # ── Handoff Metadata ──────────────────────────────────────────────────
    metadata: MetadataBlock = Field(default_factory=MetadataBlock)

    model_config = {"extra": "ignore"}


# ---------------------------------------------------------------------------
# DiscussionOutput — Discussion Mode
# ---------------------------------------------------------------------------

class DiscussionOutput(BaseModel):
    discussion_id: str
    mode: Literal["discuss"] = "discuss"
    intent_type: Literal["q_and_a", "idea_validation", "advice", "planning", "general"]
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
