"""
Frontend Agent — Error Handling & Repair Handoff

7 error codes, 12 build error patterns, structured diagnostic for Repair Agent.
"""

from __future__ import annotations

import logging
import re
from enum import StrEnum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Error Codes
# ---------------------------------------------------------------------------

class FrontendErrorCode(StrEnum):
    """All error codes the Frontend Agent can produce."""

    FE_TIMEOUT = "FE_TIMEOUT"
    FE_BUILD_FAIL = "FE_BUILD_FAIL"
    FE_INSTALL_FAIL = "FE_INSTALL_FAIL"
    FE_TOOL_ERROR = "FE_TOOL_ERROR"
    FE_MODEL_ERROR = "FE_MODEL_ERROR"
    FE_LOCK_CONTENTION = "FE_LOCK_CONTENTION"
    FE_CONTEXT_OVERFLOW = "FE_CONTEXT_OVERFLOW"


# ---------------------------------------------------------------------------
# Frontend Error Model
# ---------------------------------------------------------------------------

class FrontendError(BaseModel):
    """Structured error from the Frontend Agent."""

    code: FrontendErrorCode
    message: str
    recoverable: bool = True
    details: Dict[str, Any] = Field(default_factory=dict)

    def to_agent_error_dict(self) -> Dict[str, Any]:
        """Convert to the dict format expected by AgentResult.error."""
        return {
            "code": self.code.value,
            "message": self.message,
            "recoverable": self.recoverable,
            "details": self.details,
        }


# ---------------------------------------------------------------------------
# Repair Diagnostic (handoff to Repair Agent #10)
# ---------------------------------------------------------------------------

class RepairDiagnostic(BaseModel):
    """
    Structured diagnostic handed to the Repair Agent when the Frontend
    Agent exhausts its 2 iterations without a passing build.
    """

    agent: str = "frontend_agent"
    status: str = "build_failed"
    iterations_used: int = 0
    escalated: bool = False
    build_error_output: str = ""
    files_created: List[str] = Field(default_factory=list)
    files_with_errors: List[str] = Field(default_factory=list)
    attempted_fixes: List[str] = Field(default_factory=list)
    time_remaining_ms: int = 0
    suggestion: str = ""


def build_repair_diagnostic(
    iterations_used: int,
    escalated: bool,
    build_error_output: str,
    files_created: List[str],
    attempted_fixes: List[str],
    time_remaining_ms: int = 0,
) -> RepairDiagnostic:
    """Build a structured diagnostic for the Repair Agent."""
    # Extract files mentioned in errors
    files_with_errors = _extract_error_files(build_error_output)

    # Generate a suggestion based on error patterns
    suggestion = _generate_fix_suggestion(build_error_output)

    return RepairDiagnostic(
        iterations_used=iterations_used,
        escalated=escalated,
        build_error_output=build_error_output[:5000],  # Cap for context budget
        files_created=files_created,
        files_with_errors=files_with_errors,
        attempted_fixes=attempted_fixes,
        time_remaining_ms=time_remaining_ms,
        suggestion=suggestion,
    )


# ---------------------------------------------------------------------------
# Build Error Analyzer
# ---------------------------------------------------------------------------

class BuildErrorPattern(BaseModel):
    """A known build error pattern with fix strategy."""
    pattern: str
    error_type: str
    fix_strategy: str
    file_extraction_regex: Optional[str] = None


# Known error patterns: (regex, type, fix_strategy, file_extraction_regex|None)
_PATTERN_DEFS: List[tuple] = [
    (r"Cannot find module '([^']+)'", "import_error",
     "Check import path. Fix case sensitivity. Verify file exists.", r"in (.+?\.tsx?):"),
    (r"Type '([^']+)' is not assignable to type '([^']+)'", "type_error",
     "Read both types. Fix the assignment or add type assertion.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"Property '([^']+)' does not exist on type '([^']+)'", "type_error",
     "Add the property to the interface or fix the property name.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"Module '\"([^\"]+)\"' has no exported member '([^']+)'", "import_error",
     "Check import syntax. Use `import { X } from 'module'`.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"'([^']+)' is defined but never used", "unused_import",
     "Remove unused import/variable or add // @ts-ignore as last resort.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"Unexpected token", "syntax_error",
     "Syntax error. Read the file around the line number. Fix JSX/TSX syntax.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"Cannot find name '([^']+)'", "missing_import",
     "Missing import. Add the import statement.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"pnpm: command not found", "missing_tool",
     "Run `npm install -g pnpm` first.", None),
    (r"ERESOLVE unable to resolve", "dependency_error",
     "Add --legacy-peer-deps flag or use --no-strict-peer-dependencies.", None),
    (r"error TS\d+:", "typescript_error",
     "Read the TypeScript error, fix the type issue, and rebuild.", r"(.+?\.tsx?)\(\d+,\d+\)"),
    (r"SyntaxError: (.+)", "syntax_error",
     "Fix the syntax error in the indicated file and line.", r"(.+?\.tsx?)"),
    (r"Error: ENOENT: no such file or directory", "missing_file",
     "Create the missing file or fix the import path.", r"'([^']+)'"),
]

BUILD_ERROR_PATTERNS: List[BuildErrorPattern] = [
    BuildErrorPattern(
        pattern=p, error_type=t, fix_strategy=f,
        file_extraction_regex=r,
    )
    for p, t, f, r in _PATTERN_DEFS
]


def analyze_build_errors(build_output: str) -> List[Dict[str, Any]]:
    """Analyze build output and return structured error info (max 10)."""
    errors = []
    for pattern in BUILD_ERROR_PATTERNS:
        matches = re.finditer(pattern.pattern, build_output, re.MULTILINE)
        for match in matches:
            error_info: Dict[str, Any] = {
                "error_type": pattern.error_type,
                "message": match.group(0)[:200],
                "fix_strategy": pattern.fix_strategy,
            }

            # Try to extract the file path
            if pattern.file_extraction_regex:
                file_match = re.search(
                    pattern.file_extraction_regex, build_output[max(0, match.start() - 200):match.end() + 200]
                )
                if file_match:
                    error_info["file"] = file_match.group(1)

            errors.append(error_info)

    # Deduplicate by message
    seen = set()
    unique_errors = []
    for e in errors:
        key = e["message"]
        if key not in seen:
            seen.add(key)
            unique_errors.append(e)

    return unique_errors[:10]  # Cap at 10 errors


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def _extract_error_files(build_output: str) -> List[str]:
    """Extract file paths mentioned in build errors."""
    file_pattern = r'(?:src|public)/[\w/.-]+\.(?:tsx?|jsx?|css)'
    matches = re.findall(file_pattern, build_output)
    return list(set(matches))[:20]


def _generate_fix_suggestion(build_output: str) -> str:
    """Generate a human-readable fix suggestion from build errors."""
    errors = analyze_build_errors(build_output)
    if not errors:
        return "Build errors could not be categorized. Manual inspection recommended."

    # Focus on first error (cascading errors resolve together)
    first = errors[0]
    suggestion_parts = [
        f"Primary error type: {first['error_type']}.",
        f"Strategy: {first['fix_strategy']}",
    ]
    if "file" in first:
        suggestion_parts.append(f"Affected file: {first['file']}")

    if len(errors) > 1:
        suggestion_parts.append(
            f"Total errors: {len(errors)}. Fix the first error — "
            f"cascading errors often resolve together."
        )

    return " ".join(suggestion_parts)


def create_frontend_error(
    code: FrontendErrorCode,
    message: str,
    recoverable: bool = True,
    **details,
) -> FrontendError:
    """Factory for creating FrontendError instances."""
    return FrontendError(
        code=code,
        message=message,
        recoverable=recoverable,
        details=details,
    )
