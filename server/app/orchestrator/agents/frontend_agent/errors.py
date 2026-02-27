"""
Frontend Agent — Error Handling & Repair Handoff
=================================================

Error taxonomy:
- FE_TIMEOUT:           Agent exceeded 5 minutes
- FE_BUILD_FAIL:        pnpm build fails after max iterations
- FE_INSTALL_FAIL:      pnpm install failed
- FE_TOOL_ERROR:        Sandbox tool execution failed
- FE_MODEL_ERROR:       LLM API error (429, 500)
- FE_LOCK_CONTENTION:   Backend Agent holds write lock too long
- FE_CONTEXT_OVERFLOW:  Context window exceeded

Also provides:
- Build error pattern matching and fix strategies
- Structured diagnostic for Repair Agent handoff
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
    """
    Build a structured diagnostic for the Repair Agent.

    Args:
        iterations_used: How many iterations were consumed.
        escalated: Whether model escalation was used.
        build_error_output: Raw pnpm build error output.
        files_created: All files created during execution.
        attempted_fixes: Descriptions of repair attempts.
        time_remaining_ms: Time left in the overall pipeline.

    Returns:
        RepairDiagnostic instance ready for serialization.
    """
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


# Known error patterns and their fix strategies
BUILD_ERROR_PATTERNS: List[BuildErrorPattern] = [
    BuildErrorPattern(
        pattern=r"Cannot find module '([^']+)'",
        error_type="import_error",
        fix_strategy="Check import path. Fix case sensitivity. Verify file exists.",
        file_extraction_regex=r"in (.+?\.tsx?):",
    ),
    BuildErrorPattern(
        pattern=r"Type '([^']+)' is not assignable to type '([^']+)'",
        error_type="type_error",
        fix_strategy="Read both types. Fix the assignment or add type assertion.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"Property '([^']+)' does not exist on type '([^']+)'",
        error_type="type_error",
        fix_strategy="Add the property to the interface or fix the property name.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"Module '\"([^\"]+)\"' has no exported member '([^']+)'",
        error_type="import_error",
        fix_strategy="Check import syntax. Use `import { X } from 'module'`.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"'([^']+)' is defined but never used",
        error_type="unused_import",
        fix_strategy="Remove unused import/variable or add // @ts-ignore as last resort.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"Unexpected token",
        error_type="syntax_error",
        fix_strategy="Syntax error. Read the file around the line number. Fix JSX/TSX syntax.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"Cannot find name '([^']+)'",
        error_type="missing_import",
        fix_strategy="Missing import. Add the import statement.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"pnpm: command not found",
        error_type="missing_tool",
        fix_strategy="Run `npm install -g pnpm` first.",
    ),
    BuildErrorPattern(
        pattern=r"ERESOLVE unable to resolve",
        error_type="dependency_error",
        fix_strategy="Add --legacy-peer-deps flag or use --no-strict-peer-dependencies.",
    ),
    BuildErrorPattern(
        pattern=r"error TS\d+:",
        error_type="typescript_error",
        fix_strategy="Read the TypeScript error, fix the type issue, and rebuild.",
        file_extraction_regex=r"(.+?\.tsx?)\(\d+,\d+\)",
    ),
    BuildErrorPattern(
        pattern=r"SyntaxError: (.+)",
        error_type="syntax_error",
        fix_strategy="Fix the syntax error in the indicated file and line.",
        file_extraction_regex=r"(.+?\.tsx?)",
    ),
    BuildErrorPattern(
        pattern=r"Error: ENOENT: no such file or directory",
        error_type="missing_file",
        fix_strategy="Create the missing file or fix the import path.",
        file_extraction_regex=r"'([^']+)'",
    ),
]


def analyze_build_errors(build_output: str) -> List[Dict[str, Any]]:
    """
    Analyze build error output and return structured error information.

    Args:
        build_output: Raw stderr/stdout from pnpm build.

    Returns:
        List of dicts with error_type, message, file, fix_strategy.
    """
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
