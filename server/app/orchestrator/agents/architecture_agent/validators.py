"""
Architecture Agent — 3-Layer Validation
=========================================

Layer 1: JSON parse (json.loads)
Layer 2: Pydantic schema (BlueprintOutput.model_validate)
Layer 3: Business-rule post-checks (custom functions)

Also includes delta-mode guards (no file deletion).

Error codes:
    ARCHITECTURE_MALFORMED        — Layer 1 failed (not valid JSON)
    ARCHITECTURE_SCHEMA_INVALID   — Layer 2 or 3 failed
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from pydantic import ValidationError as PydanticValidationError

from app.orchestrator.schemas.agents.architecture_schemas import BlueprintOutput

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Validation result
# ---------------------------------------------------------------------------

@dataclass
class ValidationIssue:
    """A single validation error or warning."""
    layer: int            # 1, 2, or 3
    code: str             # e.g. "ARCHITECTURE_MALFORMED"
    message: str
    field: str = ""
    is_warning: bool = False   # warnings don't block


@dataclass
class ValidationResult:
    """Aggregate result of all validation layers."""
    passed: bool = True
    issues: List[ValidationIssue] = field(default_factory=list)
    blueprint: Optional[BlueprintOutput] = None
    raw_dict: Optional[Dict[str, Any]] = None

    def add_error(self, layer: int, code: str, message: str, *, field_name: str = "") -> None:
        self.passed = False
        self.issues.append(ValidationIssue(layer=layer, code=code, message=message, field=field_name))

    def add_warning(self, layer: int, code: str, message: str, *, field_name: str = "") -> None:
        self.issues.append(ValidationIssue(layer=layer, code=code, message=message, field=field_name, is_warning=True))

    @property
    def errors(self) -> List[ValidationIssue]:
        return [i for i in self.issues if not i.is_warning]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [i for i in self.issues if i.is_warning]

    @property
    def error_summary(self) -> str:
        """Human-readable error list for retry prompt injection."""
        lines = []
        for i, issue in enumerate(self.errors, 1):
            loc = f" (field: {issue.field})" if issue.field else ""
            lines.append(f"  {i}. [{issue.code}]{loc} {issue.message}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Layer 1: JSON parse
# ---------------------------------------------------------------------------

def _layer1_json_parse(raw: str) -> tuple[Optional[Dict[str, Any]], Optional[ValidationIssue]]:
    """
    Parse raw LLM output as JSON.

    Handles common LLM quirks:
    - Strips markdown code fences (```json ... ```)
    - Trims leading/trailing whitespace
    """
    cleaned = raw.strip()

    # Strip markdown code fences
    if cleaned.startswith("```"):
        # Remove opening fence (possibly ```json)
        first_newline = cleaned.index("\n") if "\n" in cleaned else len(cleaned)
        cleaned = cleaned[first_newline + 1:]
    if cleaned.endswith("```"):
        cleaned = cleaned[: -3].rstrip()

    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            return None, ValidationIssue(
                layer=1, code="ARCHITECTURE_MALFORMED",
                message=f"Expected JSON object, got {type(parsed).__name__}"
            )
        return parsed, None
    except json.JSONDecodeError as e:
        return None, ValidationIssue(
            layer=1, code="ARCHITECTURE_MALFORMED",
            message=f"Invalid JSON: {e}"
        )


# ---------------------------------------------------------------------------
# Layer 2: Pydantic schema
# ---------------------------------------------------------------------------

def _layer2_pydantic(parsed: Dict[str, Any]) -> tuple[Optional[BlueprintOutput], List[ValidationIssue]]:
    """Validate parsed dict against BlueprintOutput Pydantic model."""
    issues: List[ValidationIssue] = []
    try:
        bp = BlueprintOutput.model_validate(parsed)
        return bp, issues
    except PydanticValidationError as e:
        for err in e.errors():
            loc = ".".join(str(p) for p in err["loc"])
            issues.append(ValidationIssue(
                layer=2,
                code="ARCHITECTURE_SCHEMA_INVALID",
                message=err["msg"],
                field=loc,
            ))
        return None, issues


# ---------------------------------------------------------------------------
# Layer 3: Business-rule post-checks
# ---------------------------------------------------------------------------

_GENERIC_PALETTES = {
    ("#3B82F6", "#10B981"),  # tailwind blue + emerald (default template)
    ("#6366F1", "#8B5CF6"),  # indigo + violet
}


def _layer3_business_rules(bp: BlueprintOutput, intent: Optional[Dict[str, Any]] = None) -> List[ValidationIssue]:
    """
    Custom business-rule checks that go beyond Pydantic schema validation.

    Returns a list of issues (errors stop the pipeline, warnings are logged).
    """
    issues: List[ValidationIssue] = []
    intent = intent or {}

    # 3a. File tree must have at least one frontend file
    fe_files = [f for f in bp.file_tree if f.agent == "frontend"]
    if not fe_files:
        issues.append(ValidationIssue(
            layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
            message="file_tree must contain at least one frontend file",
            field="file_tree",
        ))

    # 3b. Must have at least one frontend subtask
    fe_tasks = [s for s in bp.subtasks if s.agent == "frontend"]
    if not fe_tasks:
        issues.append(ValidationIssue(
            layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
            message="subtasks must contain at least one frontend task",
            field="subtasks",
        ))

    # 3c. Backend consistency: if intent says has_backend, need backend files + api_contract
    scope = intent.get("scope", {})
    has_backend = scope.get("has_backend", False)
    if has_backend:
        be_files = [f for f in bp.file_tree if f.agent == "backend"]
        if not be_files:
            issues.append(ValidationIssue(
                layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
                message="file_tree needs backend files when has_backend is true",
                field="file_tree",
            ))
        if not bp.api_contract:
            issues.append(ValidationIssue(
                layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
                message="api_contract is required when has_backend is true",
                field="api_contract",
            ))

    # 3d. Database consistency: if intent says has_database, need database files + db_schema_sketch
    has_database = scope.get("has_database", False)
    if has_database:
        db_files = [f for f in bp.file_tree if f.agent == "database"]
        if not db_files:
            issues.append(ValidationIssue(
                layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
                message="file_tree needs database files when has_database is true",
                field="file_tree",
            ))
        if not bp.db_schema_sketch:
            issues.append(ValidationIssue(
                layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
                message="db_schema_sketch is required when has_database is true",
                field="db_schema_sketch",
            ))

    # 3e. Parallel groups should only contain valid agent short names
    valid_agents = {"frontend", "backend", "database", "seo", "content", "integration"}
    for group_idx, group in enumerate(bp.parallel_groups):
        for agent_name in group:
            if agent_name not in valid_agents:
                issues.append(ValidationIssue(
                    layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
                    message=f"parallel_groups[{group_idx}] contains invalid agent '{agent_name}'. "
                            f"Valid: {valid_agents}",
                    field="parallel_groups",
                ))

    # 3f. content_requirements.pages should not be empty
    if not bp.content_requirements.pages:
        issues.append(ValidationIssue(
            layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
            message="content_requirements.pages must not be empty",
            field="content_requirements.pages",
        ))

    # 3g. Mandatory config files must be present in file_tree
    _MANDATORY_CONFIG_FILES = {
        "postcss.config.js", "tailwind.config.js", "next.config.ts",
        "vercel.json", "package.json", "README.md",
    }
    file_basenames = {f.path.rsplit("/", 1)[-1] for f in bp.file_tree}
    missing_configs = _MANDATORY_CONFIG_FILES - file_basenames
    if missing_configs:
        issues.append(ValidationIssue(
            layer=3, code="ARCHITECTURE_SCHEMA_INVALID",
            message=f"file_tree missing mandatory config files: {sorted(missing_configs)}. "
                    "Must include client/postcss.config.js, client/tailwind.config.js, client/next.config.ts, "
                    "client/vercel.json, client/package.json, root package.json, and README.md",
            field="file_tree",
        ))

    # --- Soft checks (warnings only) ---

    # 3h. Generic palette detection (warning)
    palette_tuple = (
        bp.design_system.color_palette.primary.upper(),
        bp.design_system.color_palette.secondary.upper(),
    )
    for generic in _GENERIC_PALETTES:
        if palette_tuple == tuple(c.upper() for c in generic):
            issues.append(ValidationIssue(
                layer=3, code="ARCHITECTURE_GENERIC_PALETTE",
                message="Color palette appears to be a generic/default template palette",
                field="design_system.color_palette",
                is_warning=True,
            ))
            break

    # 3i. style_direction should not contain banned phrases
    banned = ["clean and modern", "sleek and professional", "minimalist design"]
    sd_lower = bp.design_system.style_direction.lower()
    for phrase in banned:
        if phrase in sd_lower:
            issues.append(ValidationIssue(
                layer=3, code="ARCHITECTURE_GENERIC_STYLE",
                message=f"style_direction contains generic phrase '{phrase}' — be more specific",
                field="design_system.style_direction",
                is_warning=True,
            ))

    # 3j. File count ranges (warning)
    file_count = len(bp.file_tree)
    if file_count < 5:
        issues.append(ValidationIssue(
            layer=3, code="ARCHITECTURE_FEW_FILES",
            message=f"Only {file_count} files in file_tree — consider if this is sufficient",
            field="file_tree",
            is_warning=True,
        ))
    elif file_count > 80:
        issues.append(ValidationIssue(
            layer=3, code="ARCHITECTURE_MANY_FILES",
            message=f"{file_count} files in file_tree — consider simplifying",
            field="file_tree",
            is_warning=True,
        ))

    return issues


# ---------------------------------------------------------------------------
# Delta-mode guard: no file deletion
# ---------------------------------------------------------------------------

def validate_delta_no_deletion(
    existing_file_paths: List[str],
    new_file_tree: List[Dict[str, Any]] | List[Any],
) -> List[str]:
    """
    Check that a delta blueprint does not remove any existing files.

    Args:
        existing_file_paths: Paths from the previous blueprint's file_tree.
        new_file_tree: The new file_tree entries (dicts or FileTreeEntry objects).

    Returns:
        List of paths that were removed (empty = OK).
    """
    new_paths = set()
    for entry in new_file_tree:
        if isinstance(entry, dict):
            new_paths.add(entry.get("path", ""))
        else:
            new_paths.add(getattr(entry, "path", ""))

    removed = [p for p in existing_file_paths if p not in new_paths]
    return removed


# ---------------------------------------------------------------------------
# Public: run all 3 layers
# ---------------------------------------------------------------------------

def validate_blueprint(
    raw_output: str,
    intent: Optional[Dict[str, Any]] = None,
    existing_file_paths: Optional[List[str]] = None,
    is_delta: bool = False,
) -> ValidationResult:
    """
    Run the full 3-layer validation pipeline.

    Args:
        raw_output: Raw string from the LLM.
        intent: Intent analysis dict (for context-aware checks).
        existing_file_paths: For delta mode — previous file paths.
        is_delta: Whether this is a modification/delta blueprint.

    Returns:
        ValidationResult with .passed, .blueprint, .issues, .error_summary.
    """
    result = ValidationResult()

    # ── Layer 1: JSON parse ──
    parsed, l1_issue = _layer1_json_parse(raw_output)
    if l1_issue:
        result.add_error(l1_issue.layer, l1_issue.code, l1_issue.message)
        return result
    result.raw_dict = parsed

    # ── Layer 2: Pydantic schema ──
    bp, l2_issues = _layer2_pydantic(parsed)
    for issue in l2_issues:
        if issue.is_warning:
            result.add_warning(issue.layer, issue.code, issue.message, field_name=issue.field)
        else:
            result.add_error(issue.layer, issue.code, issue.message, field_name=issue.field)

    if bp is None:
        return result  # Can't run layer 3 without a valid blueprint

    # ── Layer 3: Business rules ──
    l3_issues = _layer3_business_rules(bp, intent)
    for issue in l3_issues:
        if issue.is_warning:
            result.add_warning(issue.layer, issue.code, issue.message, field_name=issue.field)
        else:
            result.add_error(issue.layer, issue.code, issue.message, field_name=issue.field)

    # ── Delta-mode guard ──
    if is_delta and existing_file_paths:
        file_entries = parsed.get("file_tree", []) if parsed else []
        removed = validate_delta_no_deletion(existing_file_paths, file_entries)
        if removed:
            result.add_error(
                3, "ARCHITECTURE_SCHEMA_INVALID",
                f"Delta blueprint removed existing files: {removed}. Re-add them.",
                field_name="file_tree",
            )

    # ── Delta flag consistency ──
    if is_delta and bp and not bp.is_delta:
        result.add_error(
            3, "ARCHITECTURE_SCHEMA_INVALID",
            "Modification mode requires is_delta=true in the blueprint",
            field_name="is_delta",
        )

    if result.passed:
        result.blueprint = bp

    return result
