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
# Layer 3: Output validation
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
    Layer 3: Validate the classified IntentOutput against semantic rules.
    Returns ValidationResult with all errors (not fail-fast).
    """
    result = ValidationResult(passed=True)

    # R01: bug_fix intent requires project memory
    if output.intent == "bug_fix" and not has_project_memory:
        result.add(
            "E041_BUGFIX_WITHOUT_MEMORY",
            "intent=bug_fix requires project memory",
            "intent"
        )

    # R02: modification intent requires project memory
    if output.intent == "modification" and not has_project_memory:
        result.add(
            "E040_MOD_WITHOUT_MEMORY",
            "intent=modification requires project memory",
            "intent"
        )

    # R03: needs_backend must equal scope.has_backend
    if output.needs_backend != output.scope.has_backend:
        result.add(
            "E030_INVARIANT_BACKEND",
            f"needs_backend ({output.needs_backend}) must equal scope.has_backend ({output.scope.has_backend})",
            "needs_backend"
        )

    # R04: needs_database must equal scope.has_database
    if output.needs_database != output.scope.has_database:
        result.add(
            "E031_INVARIANT_DATABASE",
            f"needs_database ({output.needs_database}) must equal scope.has_database ({output.scope.has_database})",
            "needs_database"
        )

    # R05: complexity=simple must not have backend, database, or auth
    if output.complexity == "simple":
        if output.scope.has_backend:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple cannot have backend", "complexity")
        if output.scope.has_database:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple cannot have database", "complexity")
        if output.scope.has_auth:
            result.add("E_COMPLEXITY_CONFLICT", "complexity=simple cannot have auth", "complexity")

    # R06: valid_prompt=true with intent set must have non-empty pages
    if output.valid_prompt and output.intent in ("new_project", "plan") and not output.scope.pages:
        result.add("E060_EMPTY_PAGES", "scope.pages cannot be empty when intent is new_project or plan", "scope.pages")

    # R09: business_type must be canonical
    if output.business_type not in VALID_BUSINESS_TYPES:
        result.add("E020_INVALID_ENUM", f"business_type '{output.business_type}' is not a valid canonical value", "business_type")

    # R10: complexity must be a valid tier
    if output.complexity not in ("simple", "standard", "complex"):
        result.add("E_INVALID_COMPLEXITY", f"complexity '{output.complexity}' must be simple/standard/complex", "complexity")

    # R11: third_party_hints with "stripe" requires needs_backend
    if "stripe" in output.third_party_hints and not output.needs_backend:
        result.add("E_STRIPE_NO_BACKEND", "stripe in third_party_hints requires needs_backend=true", "needs_backend")

    # R12: valid_prompt=false should have intent=null
    if not output.valid_prompt and output.intent is not None:
        result.add("E_INVALID_PROMPT_INTENT", "valid_prompt=false requires intent=null", "intent")

    # ── Iteration 2 Rules ─────────────────────────────────────────────

    # R18: Invalid state cleanup — execute first for valid_prompt=false
    # When valid_prompt=false, zero out all actionable fields
    if not output.valid_prompt:
        output.scope.pages = []
        output.scope.features = []
        output.needs_backend = False
        output.needs_database = False
        output.scope.has_backend = False
        output.scope.has_database = False
        output.scope.has_auth = False

    # R15: Auth requires backend and database
    if output.scope.has_auth:
        if not output.scope.has_backend:
            output.scope.has_backend = True
            output.needs_backend = True
        if not output.scope.has_database:
            output.scope.has_database = True
            output.needs_database = True

    # R17: Stripe checkout in features requires checkout or cart in pages
    features = [f.lower() for f in output.scope.features]
    if "stripe-checkout" in features:
        page_slugs = [p.lower() for p in output.scope.pages]
        if "checkout" not in page_slugs and "cart" not in page_slugs:
            if output.valid_prompt and output.scope.pages:
                output.scope.pages.append("checkout")

    # R16: Modification/bug_fix needs scope — pages required
    if output.intent in ["modification", "bug_fix"] and not output.scope.pages:
        result.add(
            "E_MOD_NEEDS_SCOPE",
            "modification/bug_fix intent requires scope.pages",
            "scope.pages",
        )

    return result
