"""TODO 2.4 — Approval Payload Builders.

Build rich, agent-specific review payloads for each HITL checkpoint.
These payloads are sent to the frontend so the user can make informed
approve/reject decisions.

Each builder extracts the relevant parts of agent output and formats
them for UI rendering (color swatches, screenshots, audit scores, etc.).
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("savannah.hitl.payloads")


def build_intent_review_payload(state: dict) -> dict[str, Any]:
    """Build review payload after Intent agent.

    Shows: classified intent, complexity, required agents, parsed requirements.
    User confirms the pipeline understands what they want.
    """
    intent = state.get("intent_output", {})
    data = intent.get("data", intent)

    return {
        "type": "intent_review",
        "intent_type": data.get("intent_type", "unknown"),
        "complexity": data.get("complexity", "unknown"),
        "required_agents": data.get("required_agents", []),
        "parsed_requirements": data.get("parsed_requirements", {}),
        "ambiguity_flags": data.get("ambiguity_flags", []),
        "summary": _intent_summary(data),
    }


def build_design_review_payload(state: dict) -> dict[str, Any]:
    """Build review payload after Design agent.

    Shows: color palette, typography, layout direction, component list,
    file tree, and API contract. The core creative review checkpoint.
    """
    design = state.get("architecture_output", {})
    data = design.get("data", design)

    theme = data.get("theme", {})
    typography = data.get("typography", {})
    layout = data.get("layout", {})
    components = data.get("components", [])

    return {
        "type": "design_review",
        "theme": {
            "primary": theme.get("primary", "#000000"),
            "secondary": theme.get("secondary", "#666666"),
            "accent": theme.get("accent", "#0066FF"),
            "background": theme.get("bg", theme.get("background", "#FFFFFF")),
            "text": theme.get("text", "#111111"),
            "palette_preview": _build_palette_preview(theme),
        },
        "typography": {
            "heading_font": typography.get("heading_font", "Inter"),
            "body_font": typography.get("body_font", "Inter"),
            "heading_sizes": typography.get("sizes", {}),
            "font_weights": typography.get("weights", {}),
        },
        "layout": {
            "page_count": len(layout) if isinstance(layout, list) else len(layout.get("pages", [])),
            "pages": _summarize_layouts(layout),
            "direction": layout.get("direction", "ltr") if isinstance(layout, dict) else "ltr",
        },
        "components": [
            {
                "name": c.get("name", "Unknown"),
                "type": c.get("type", ""),
                "description": c.get("description", ""),
            }
            for c in components[:20]  # Cap for UI
        ],
        "file_tree": data.get("file_tree", {}),
        "api_contract": data.get("api_contract"),
        "summary": _design_summary(data),
    }


def build_frontend_review_payload(state: dict) -> dict[str, Any]:
    """Build review payload after Frontend agent.

    Shows: screenshot, preview URL, files created, page list.
    The visual review checkpoint — user sees what was built.
    """
    frontend = state.get("frontend_output", {})
    data = frontend.get("data", frontend)

    return {
        "type": "frontend_review",
        "screenshot_url": data.get("screenshot_url", ""),
        "preview_url": data.get("preview_url", ""),
        "files_created": frontend.get("files_created", []),
        "file_count": len(frontend.get("files_created", [])),
        "pages_built": data.get("pages", []),
        "page_count": len(data.get("pages", [])),
        "build_success": data.get("build_success", True),
        "page_screenshots": data.get("page_screenshots", {}),
        "summary": f"Frontend built: {len(frontend.get('files_created', []))} files, "
                   f"{len(data.get('pages', []))} pages",
    }


def build_testing_review_payload(state: dict) -> dict[str, Any]:
    """Build review payload after Testing agent.

    Shows: test results, pass/fail counts, error details, screenshots.
    User decides whether to deploy with known issues or request fixes.
    """
    testing = state.get("testing_output", {})
    data = testing.get("data", testing)

    # Check if repair was attempted
    repair = state.get("repair_output", {})
    repair_attempted = bool(repair) and repair.get("agent_name") == "repair"

    return {
        "type": "testing_review",
        "build_success": data.get("build_success", False),
        "pass_count": data.get("pass_count", 0),
        "fail_count": data.get("fail_count", 0),
        "type_errors": _truncate_errors(data.get("type_errors", []), 10),
        "lint_errors": _truncate_errors(data.get("lint_errors", []), 10),
        "error_details": _truncate_errors(data.get("error_details", []), 10),
        "runtime_healthy": data.get("runtime_healthy", False),
        "page_screenshots": data.get("page_screenshots", {}),
        "repair_attempted": repair_attempted,
        "repair_status": repair.get("status", "") if repair_attempted else None,
        "summary": _testing_summary(data, repair_attempted),
    }


def build_pre_deploy_review_payload(state: dict) -> dict[str, Any]:
    """Build review payload before Deployment.

    Shows: final site preview, audit scores, security issues,
    performance metrics. Last chance to catch problems.
    """
    deployment = state.get("deployment_output", {})
    deploy_data = deployment.get("data", deployment)

    audit = state.get("audit_output", {})
    audit_data = audit.get("data", audit)

    # Aggregate scores
    scores = audit_data.get("scores", {})
    security_issues = audit_data.get("security_issues", [])
    has_critical = any(
        issue.get("severity") == "critical"
        for issue in security_issues
    )

    return {
        "type": "pre_deploy_review",
        "live_url": deploy_data.get("live_url", ""),
        "deployment_id": deploy_data.get("deployment_id", ""),
        "health_check_passed": deploy_data.get("health_check_passed", False),
        "screenshot_url": deploy_data.get("screenshot_url", ""),
        "audit": {
            "lighthouse_performance": scores.get("lighthouse_performance"),
            "lighthouse_accessibility": scores.get("lighthouse_accessibility"),
            "lighthouse_seo": scores.get("lighthouse_seo"),
            "secrets_found": scores.get("secrets_found", False),
            "npm_vulnerabilities": scores.get("npm_vulnerabilities", 0),
            "xss_issues": scores.get("xss_issues", 0),
        },
        "security_issues": security_issues[:10],
        "has_critical_issues": has_critical,
        "deploy_blocked": has_critical or scores.get("secrets_found", False),
        "summary": _deploy_summary(deploy_data, audit_data),
    }


# ---------------------------------------------------------------------------
# Dispatcher — pick the right builder based on checkpoint ID
# ---------------------------------------------------------------------------

_PAYLOAD_BUILDERS = {
    "after_intent": build_intent_review_payload,
    "after_design": build_design_review_payload,
    "after_frontend": build_frontend_review_payload,
    "after_testing": build_testing_review_payload,
    "before_deploy": build_pre_deploy_review_payload,
}


def build_review_payload(checkpoint_id: str, state: dict) -> dict[str, Any]:
    """Build the appropriate review payload for a checkpoint.

    This is the main entry point — called by checkpoint nodes.
    """
    builder = _PAYLOAD_BUILDERS.get(checkpoint_id)
    if builder is None:
        logger.warning("No payload builder for checkpoint '%s'", checkpoint_id)
        return {"type": "generic_review", "checkpoint": checkpoint_id}
    return builder(state)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_palette_preview(theme: dict) -> list[dict[str, str]]:
    """Build ordered color swatches for UI rendering."""
    order = ["primary", "secondary", "accent", "bg", "background", "text"]
    swatches = []
    seen = set()
    for key in order:
        color = theme.get(key)
        if color and color not in seen:
            swatches.append({"name": key, "color": color})
            seen.add(color)
    return swatches


def _summarize_layouts(layout: Any) -> list[dict[str, Any]]:
    """Summarize page layouts for compact display."""
    pages = layout if isinstance(layout, list) else layout.get("pages", [])
    summaries = []
    for page in pages[:10]:
        if isinstance(page, dict):
            summaries.append({
                "slug": page.get("slug", "/"),
                "title": page.get("title", "Untitled"),
                "section_count": len(page.get("sections", [])),
            })
    return summaries


def _truncate_errors(errors: list, limit: int) -> list:
    """Truncate error list for UI display."""
    if len(errors) <= limit:
        return errors
    return errors[:limit] + [{"_truncated": True, "remaining": len(errors) - limit}]


def _intent_summary(data: dict) -> str:
    intent_type = data.get("intent_type", "unknown")
    complexity = data.get("complexity", "unknown")
    agents = data.get("required_agents", [])
    return f"{intent_type} ({complexity}), {len(agents)} agents needed"


def _design_summary(data: dict) -> str:
    theme = data.get("theme", {})
    components = data.get("components", [])
    primary = theme.get("primary", "?")
    return f"Primary: {primary}, {len(components)} components"


def _testing_summary(data: dict, repair_attempted: bool) -> str:
    passed = data.get("pass_count", 0)
    failed = data.get("fail_count", 0)
    build_ok = data.get("build_success", False)
    repair_note = " (after repair)" if repair_attempted else ""
    status = "✓ build OK" if build_ok else "✗ build failed"
    return f"{status}, {passed} pass / {failed} fail{repair_note}"


def _deploy_summary(deploy_data: dict, audit_data: dict) -> str:
    url = deploy_data.get("live_url", "pending")
    health = "healthy" if deploy_data.get("health_check_passed") else "unhealthy"
    scores = audit_data.get("scores", {})
    perf = scores.get("lighthouse_performance", "?")
    return f"URL: {url} ({health}), performance: {perf}"
