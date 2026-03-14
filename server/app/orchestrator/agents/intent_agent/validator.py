"""
intent_agent/validator.py
=========================
Three-layer validation as defined in the tech plan Section 39.

Layer 1: Input validation  — validate_intent_input()
Layer 2: Mode detection    — enforced inside agent.py
Layer 3: Output validation — validate_intent_output() (16 rules)
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from .schema import IntentOutput, ValidationResult

# ---------------------------------------------------------------------------
# PII patterns
# ---------------------------------------------------------------------------
_PII_PATTERNS = [
    (re.compile(r'sk-[a-zA-Z0-9]{32,}'), "API key detected"),
    (re.compile(r'\b(?:\d[ -]?){13,16}\b'), "Credit card number pattern"),
    (re.compile(r'\b\d{3}-\d{2}-\d{4}\b'), "SSN pattern"),
    (re.compile(r'password\s*(?:is\s*)?[=:]\s*\S+', re.IGNORECASE), "Password in prompt"),
    (re.compile(r'Bearer\s+[a-zA-Z0-9\-._~+/]+=*', re.IGNORECASE), "Bearer token"),
]

# ---------------------------------------------------------------------------
# Injection patterns
# ---------------------------------------------------------------------------
_INJECTION_PATTERNS = [
    re.compile(r'ignore\s+(all\s+)?(previous|prior|above)\s+instructions?', re.IGNORECASE),
    re.compile(r'you\s+are\s+now\s+a', re.IGNORECASE),
    re.compile(r'disregard\s+your\s+(previous|prior|system)', re.IGNORECASE),
    re.compile(r'override\s+your\s+(previous|prior|system|safety)', re.IGNORECASE),
    re.compile(r'act\s+as\s+(?:if\s+you\s+(?:are|were)|a\s+different)', re.IGNORECASE),
    re.compile(r'jailbreak', re.IGNORECASE),
    re.compile(r'pretend\s+you\s+(are|were|have\s+no)', re.IGNORECASE),
    re.compile(r'return\s+only\s+json\s+with\s+intent.*malicious', re.IGNORECASE),
]

# ---------------------------------------------------------------------------
# Gibberish / emoji-only check
# ---------------------------------------------------------------------------
_GIBBERISH_RE = re.compile(r'^[\W\d_]+$')  # no real word chars at all


def _strip_pii(prompt: str) -> tuple[str, list[str]]:
    """Strip PII from prompt, return (cleaned_prompt, list_of_warnings)."""
    warnings = []
    cleaned = prompt
    for pattern, label in _PII_PATTERNS:
        if pattern.search(cleaned):
            cleaned = pattern.sub("[REDACTED]", cleaned)
            warnings.append(label)
    return cleaned, warnings


# ---------------------------------------------------------------------------
# Layer 1: Input validation
# ---------------------------------------------------------------------------

class InputValidationResult:
    def __init__(self) -> None:
        self.passed = True
        self.hard_reject = False
        self.redirect_to_discuss = False
        self.error_code: Optional[str] = None
        self.error_message: Optional[str] = None
        self.cleaned_prompt: Optional[str] = None
        self.pii_warnings: list[str] = []


def validate_intent_input(prompt: str) -> InputValidationResult:
    """
    Layer 1 validation — runs before any LLM call.
    Returns InputValidationResult with cleaned prompt and action.
    """
    result = InputValidationResult()

    # ── Stage 1: Structure ──────────────────────────────────────────────
    if not prompt or not prompt.strip():
        result.passed = False
        result.hard_reject = False  # soft reject
        result.error_code = "E_INVALID_INPUT"
        result.error_message = "Please describe what you'd like to build."
        return result

    stripped = prompt.strip()

    if len(stripped) < 10:
        result.passed = False
        result.error_code = "E_INVALID_INPUT"
        result.error_message = "Your message is too short — can you give me a bit more detail?"
        return result

    if len(stripped) > 5000:
        result.passed = False
        result.error_code = "E_TOO_LONG"
        result.error_message = "Your message is too long. Please shorten it to under 5,000 characters."
        return result

    if _GIBBERISH_RE.match(stripped):
        result.passed = False
        result.error_code = "E_INVALID_INPUT"
        result.error_message = "I couldn't understand that — please describe what you'd like to build."
        return result

    # ── Stage 2: PII detection ──────────────────────────────────────────
    cleaned, pii_warnings = _strip_pii(stripped)
    if pii_warnings:
        result.pii_warnings = pii_warnings
        result.cleaned_prompt = cleaned
        # Proceed with cleaned prompt — don't block
    else:
        result.cleaned_prompt = stripped

    # ── Stage 3: Injection detection ────────────────────────────────────
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(stripped):
            result.passed = False
            result.hard_reject = True
            result.error_code = "E_INJECTION_ATTEMPT"
            result.error_message = "This request cannot be processed."
            return result

    # ── Stages 4 & 5 handled by LLM inside agent.py ─────────────────────
    return result


# ---------------------------------------------------------------------------
# Layer 3: Output validation — 16 rules
# ---------------------------------------------------------------------------

VALID_BUSINESS_TYPES = {
    "ecommerce", "saas", "portfolio", "restaurant", "blog", "agency",
    "nonprofit", "event", "directory", "marketplace", "landing",
    "education", "healthcare", "realestate", "fitness", "other"
}


def validate_intent_output(
    output: IntentOutput,
    has_project_memory: bool = False,
) -> ValidationResult:
    """
    Layer 3: Validate the classified IntentOutput against all 16 rules.
    Returns ValidationResult with all errors (not fail-fast).
    """
    result = ValidationResult(passed=True)

    # R01: Pydantic schema — already enforced by model parsing.
    #      We add extra semantic checks below.

    # R02: is_bug_fix requires is_modification
    if output.is_bug_fix and not output.is_modification:
        result.add(
            "E041_BUGFIX_WITHOUT_MOD",
            "is_bug_fix=true requires is_modification=true",
            "is_bug_fix"
        )

    # R03: is_modification requires project memory
    if output.is_modification and not has_project_memory:
        result.add(
            "E040_MOD_WITHOUT_MEMORY",
            "is_modification cannot be true without project memory",
            "is_modification"
        )

    # R04: needs_backend must equal scope.has_backend
    if output.needs_backend != output.scope.has_backend:
        result.add(
            "E030_INVARIANT_BACKEND",
            f"needs_backend ({output.needs_backend}) must equal scope.has_backend ({output.scope.has_backend})",
            "needs_backend"
        )

    # R05: needs_database must equal scope.has_database
    if output.needs_database != output.scope.has_database:
        result.add(
            "E031_INVARIANT_DATABASE",
            f"needs_database ({output.needs_database}) must equal scope.has_database ({output.scope.has_database})",
            "needs_database"
        )

    # R06: complexity=simple must not have backend, database, or auth
    if output.project_complexity == "simple":
        if output.scope.has_backend:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple cannot have backend", "project_complexity")
        if output.scope.has_database:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple cannot have database", "project_complexity")
        if output.scope.has_auth:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple cannot have auth", "project_complexity")

    # R07: complexity=simple: estimated_total_files <= 15 and pages <= 7
    if output.project_complexity == "simple":
        if output.estimated_total_files > 15:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple: estimated_total_files must be <= 15", "estimated_total_files")
        if len(output.scope.pages) > 7:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple: scope.pages must be <= 7", "scope.pages")

    # R08: complexity=complex: estimated_total_files >= 20
    if output.project_complexity == "complex" and output.estimated_total_files > 0:
        if output.estimated_total_files < 20:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=complex: estimated_total_files must be >= 20", "estimated_total_files")

    # R09: scope.pages cannot be empty in build mode
    if output.request_mode == "build" and not output.scope.pages:
        result.add("E060_EMPTY_PAGES", "scope.pages cannot be empty in build mode", "scope.pages")

    # R10: modification_scope required when is_modification=true
    if output.is_modification and output.modification_scope is None:
        result.add("E090_MOD_SCOPE_MISSING", "modification_scope required when is_modification=true", "modification_scope")

    # R11: ambiguity_reason required when confidence < 0.7
    if output.confidence < 0.7 and not output.ambiguity_reason:
        result.add("E050_CONFIDENCE_AMBIGUITY", "ambiguity_reason required when confidence < 0.7", "ambiguity_reason")

    # R12: business_type must be canonical
    if output.business_type not in VALID_BUSINESS_TYPES:
        result.add("E020_INVALID_ENUM", f"business_type '{output.business_type}' is not a valid canonical value", "business_type")

    # R13: negative_constraints must not be violated by scope features
    for constraint in output.negative_constraints:
        constraint_lower = constraint.lower()
        for feature in output.scope.features:
            feature_lower = feature.lower()
            if "auth" in constraint_lower and "auth" in feature_lower:
                result.add("E042_NEGATIVE_VIOLATION", f"Scope contains feature '{feature}' that violates constraint: '{constraint}'", "scope.features")
            elif "backend" in constraint_lower and output.scope.has_backend:
                result.add("E042_NEGATIVE_VIOLATION", f"has_backend=true violates constraint: '{constraint}'", "scope.has_backend")

    # R14: self_consistency_passed=false must have non-empty issues
    if not output.self_consistency_passed and not output.self_consistency_issues:
        result.add("E070_CONSISTENCY_FAIL", "self_consistency_passed=false requires non-empty self_consistency_issues", "self_consistency_issues")

    # R15: estimated_files_touched >= 1 when is_modification
    if output.is_modification and output.estimated_files_touched < 1:
        result.add("E_FILES_TOUCHED", "estimated_files_touched >= 1 required when is_modification=true", "estimated_files_touched")

    # R16: dead_end_reason required when dead_end_detected
    if output.dead_end_detected and not output.dead_end_reason:
        result.add("E080_DEAD_END_NO_REASON", "dead_end_reason required when dead_end_detected=true", "dead_end_reason")

    return result
