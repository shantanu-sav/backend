"""
intent_agent/schema.py
======================
Pydantic models for IntentAgent outputs.

Streamlined schema (~25 fields) that drives 10 orchestration signals:
  1. Pipeline path (full / fix / feature / plan)
  2. Which agents run (DB, Backend, Integration — conditional)
  3. Complexity tier (simple / standard / complex)
  4. Scope (frontend / backend / fullstack)
  5. Design mode (full blueprint / delta / none)
  6. Third-party integrations (stripe, supabase-auth, resend, …)
  7. Content tone
  8. Framework selection hint
  9. Valid prompt detection
  10. Research Agent trigger
"""

from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class ScopeBlock(BaseModel):
    pages: List[str] = Field(default_factory=lambda: ["home"], description="Canonical kebab-case page slugs")
    features: List[str] = Field(default_factory=list)
    has_backend: bool = False
    has_database: bool = False
    has_auth: bool = False


# ---------------------------------------------------------------------------
# IntentOutput
# ---------------------------------------------------------------------------

class IntentOutput(BaseModel):
    # ── Core Classification ────────────────────────────────────────────────
    intent: Optional[str] = None  # "new_project" | "modification" | "bug_fix" | "frontend_only" | "plan" | null

    # ── Business Context ──────────────────────────────────────────────────
    business_type: str = "other"
    business_name: Optional[str] = None
    business_description: str = ""

    # ── Complexity (single tier — drives timeouts, models, cost budgets) ──
    complexity: str = "simple"  # "simple" | "standard" | "complex"

    # ── Scope (drives codegen fan-out: frontend / backend / fullstack) ────
    scope: ScopeBlock = Field(default_factory=ScopeBlock)

    # ── Routing Signals ───────────────────────────────────────────────────
    needs_backend: bool = False
    needs_database: bool = False
    third_party_hints: List[str] = Field(default_factory=list)  # e.g. ["stripe", "resend", "supabase-auth"]

    # ── Design Hints ──────────────────────────────────────────────────────
    tone: Optional[str] = None
    target_audience: Optional[str] = None
    color_preferences: Optional[str] = None
    reference_sites: List[str] = Field(default_factory=list)

    # ── Prompt Validity ───────────────────────────────────────────────────
    valid_prompt: bool = True  # false → conversational / generic / non-actionable

    # ── Research Agent Trigger ────────────────────────────────────────────
    research_agent: bool = False

    model_config = {"extra": "ignore"}


# ---------------------------------------------------------------------------
# Routing block (computed post-LLM by IntentRouter, not filled by the model)
# ---------------------------------------------------------------------------

class RoutingBlock(BaseModel):
    should_continue: bool = False
    reason: str = ""
    pipeline_name: Optional[str] = None
    pipeline_path: Optional[str] = None  # "full" | "fix" | "feature" | "plan" | null
    pipeline_agents: List[str] = Field(default_factory=list)
    stop_on_failure: bool = True
    intent: Optional[str] = None
    complexity: Optional[str] = None
    scope_type: Optional[str] = None  # "frontend" | "backend" | "fullstack" | null
    design_mode: Optional[str] = None  # "full_blueprint" | "delta" | "none" | null
    research_agent_should_call: bool = False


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
