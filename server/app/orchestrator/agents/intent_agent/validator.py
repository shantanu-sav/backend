"""
intent_agent/validator.py
=========================
Three-layer validation:

Layer 1: Input validation  — validate_intent_input()
Layer 2: Mode detection    — enforced inside agent.py
Layer 3: Output validation — validate_intent_output()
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

_GIBBERISH_RE = re.compile(r'^[\W\d_]+$')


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
    """Layer 1 validation — runs before any LLM call."""
    result = InputValidationResult()

    if not prompt or not prompt.strip():
        result.passed = False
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

    # PII detection
    cleaned, pii_warnings = _strip_pii(stripped)
    if pii_warnings:
        result.pii_warnings = pii_warnings
        result.cleaned_prompt = cleaned
    else:
        result.cleaned_prompt = stripped

    # Injection detection
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(stripped):
            result.passed = False
            result.hard_reject = True
            result.error_code = "E_INJECTION_ATTEMPT"
            result.error_message = "This request cannot be processed."
            return result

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
    Layer 3: Validate the classified IntentOutput.
    Returns ValidationResult with all errors (not fail-fast).
    """
    result = ValidationResult(passed=True)

    # R01: business_type must be canonical
    if output.business_type not in VALID_BUSINESS_TYPES:
        result.add(
            "E_INVALID_BUSINESS_TYPE",
            f"business_type '{output.business_type}' is not valid",
            "business_type"
        )

    # R02: complexity must be valid
    if output.complexity not in ("simple", "standard", "complex"):
        result.add(
            "E_INVALID_COMPLEXITY",
            f"complexity '{output.complexity}' must be simple, standard, or complex",
            "complexity"
        )

    # R03: intent must be one of the supported values
    valid_intents = ("new_project", "modification", "bug_fix", "discussion")
    if output.intent not in valid_intents:
        result.add(
            "E_INVALID_INTENT",
            f"intent '{output.intent}' is not valid; must be one of {', '.join(valid_intents)}",
            "intent"
        )

    # R04: scope.pages cannot be empty for new_project
    if output.intent == "new_project" and not output.scope.pages:
        result.add(
            "E_EMPTY_PAGES",
            "scope.pages cannot be empty for new_project",
            "scope.pages"
        )

    # R05: modification/bug_fix require project memory
    if output.intent in ("modification", "bug_fix") and not has_project_memory:
        result.add(
            "E_MOD_WITHOUT_MEMORY",
            f"intent='{output.intent}' requires project memory in context",
            "intent"
        )

    # R06: needs_backend consistency
    backend_features = {"stripe-checkout", "subscriptions", "auth", "role-based-access",
                        "admin-panel", "cms", "booking", "donations"}
    has_backend_feature = any(f in backend_features for f in output.scope.features)
    if has_backend_feature and not output.needs_backend:
        result.add(
            "E_BACKEND_MISMATCH",
            "Features suggest backend is needed but needs_backend=false",
            "needs_backend"
        )

    return result
