"""
Frontend Agent — Guardrails
============================

Soft validation checks that run AFTER the build succeeds.
These are logged and reported but do NOT block the agent from succeeding.

Checks:
1. Placeholder text scanner — regex for "Lorem ipsum", "placeholder", etc.
2. Content embedding verifier — check Content Agent strings appear in output
3. File count validator — compare created files vs blueprint file_tree
4. SEO metadata checker — verify export const metadata in page files
5. Tailwind config validator — compare colors/fonts vs design_system
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Placeholder Text Patterns
# ---------------------------------------------------------------------------

PLACEHOLDER_PATTERNS = [
    r"lorem\s+ipsum",
    r"\bplaceholder\b",
    r"your\s+company\s+name",
    r"your\s+business\s+name",
    r"example\.com",
    r"todo:\s*replace",
    r"TODO:\s*add\s+content",
    r"insert\s+(?:text|content|copy)\s+here",
    r"sample\s+(?:text|content)",
    r"dummy\s+(?:text|content|data)",
    r"replace\s+(?:this|with)",
]

_placeholder_re = re.compile(
    "|".join(PLACEHOLDER_PATTERNS), re.IGNORECASE
)


async def scan_for_placeholders(sandbox, files: List[str]) -> List[Dict[str, Any]]:
    """
    Scan generated files for placeholder text.

    Args:
        sandbox: SandboxManager instance.
        files: List of file paths to scan.

    Returns:
        List of dicts with file, line, match for each placeholder found.
    """
    violations = []

    for filepath in files:
        # Only scan code files, not config
        if not any(filepath.endswith(ext) for ext in (".tsx", ".ts", ".jsx", ".js", ".css")):
            continue

        try:
            content = await sandbox.read_file(filepath)
            for i, line in enumerate(content.split("\n"), 1):
                match = _placeholder_re.search(line)
                if match:
                    violations.append({
                        "file": filepath,
                        "line": i,
                        "match": match.group(0),
                        "context": line.strip()[:100],
                    })
        except Exception as exc:
            logger.debug(f"Guardrail: could not read {filepath}: {exc}")

    if violations:
        logger.warning(
            f"Guardrail: found {len(violations)} placeholder text instances "
            f"across {len(set(v['file'] for v in violations))} files"
        )

    return violations


async def verify_content_embedding(
    sandbox,
    content_data: Dict[str, Any],
    files: List[str],
) -> Dict[str, Any]:
    """
    Verify that Content Agent strings appear in the generated files.

    Samples key content strings and checks if they're found in the output.

    Args:
        sandbox: SandboxManager instance.
        content_data: Content Agent output.
        files: List of generated file paths.

    Returns:
        Dict with total_strings, found_count, missing_strings, percentage.
    """
    # Extract sample strings from content data
    sample_strings = _extract_content_strings(content_data, max_samples=20)

    if not sample_strings:
        return {"total_strings": 0, "found_count": 0, "percentage": 100.0, "note": "No content strings to verify"}

    # Read all code files into a single blob for searching
    all_content = ""
    for filepath in files:
        if any(filepath.endswith(ext) for ext in (".tsx", ".ts", ".jsx", ".js")):
            try:
                content = await sandbox.read_file(filepath)
                all_content += content + "\n"
            except Exception:
                pass

    found_count = 0
    missing = []
    for s in sample_strings:
        if s in all_content:
            found_count += 1
        else:
            missing.append(s[:80])

    percentage = (found_count / len(sample_strings) * 100) if sample_strings else 100.0

    result = {
        "total_strings": len(sample_strings),
        "found_count": found_count,
        "missing_count": len(missing),
        "percentage": round(percentage, 1),
        "missing_strings": missing[:5],  # Only report first 5
    }

    if percentage < 90:
        logger.warning(
            f"Guardrail: content embedding at {percentage:.1f}% "
            f"({found_count}/{len(sample_strings)} strings found)"
        )

    return result


def verify_file_count(
    blueprint: Dict[str, Any],
    files_created: List[str],
) -> Dict[str, Any]:
    """
    Compare created files vs blueprint's file_tree.

    Args:
        blueprint: Design Agent blueprint.
        files_created: Files actually created.

    Returns:
        Dict with expected, actual, missing, extra counts.
    """
    file_tree = blueprint.get("file_tree", [])

    # Extract expected frontend files from file_tree
    expected_files = set()
    for entry in file_tree:
        if isinstance(entry, dict):
            agent = entry.get("agent", "")
            path = entry.get("path", "")
            if agent == "frontend" and path:
                expected_files.add(path)
        elif isinstance(entry, str):
            expected_files.add(entry)

    created_set = set(files_created)

    missing = expected_files - created_set
    extra = created_set - expected_files

    result = {
        "expected_count": len(expected_files),
        "actual_count": len(files_created),
        "missing_count": len(missing),
        "extra_count": len(extra),
        "missing_files": sorted(missing)[:10],
        "extra_files": sorted(extra)[:10],
    }

    if missing:
        logger.warning(
            f"Guardrail: {len(missing)} expected files not created: "
            f"{sorted(missing)[:5]}"
        )

    return result


async def verify_seo_metadata(
    sandbox,
    files: List[str],
) -> Dict[str, Any]:
    """
    Check that page files have metadata exports.

    Scans page.tsx files for `export const metadata` or
    `export async function generateMetadata`.

    Args:
        sandbox: SandboxManager instance.
        files: List of generated file paths.

    Returns:
        Dict with total_pages, pages_with_metadata, percentage.
    """
    page_files = [f for f in files if f.endswith("page.tsx") or f.endswith("page.ts")]
    pages_with_metadata = 0
    pages_missing = []

    for filepath in page_files:
        try:
            content = await sandbox.read_file(filepath)
            has_metadata = (
                "export const metadata" in content
                or "export function generateMetadata" in content
                or "export async function generateMetadata" in content
            )
            if has_metadata:
                pages_with_metadata += 1
            else:
                pages_missing.append(filepath)
        except Exception:
            pass

    percentage = (pages_with_metadata / len(page_files) * 100) if page_files else 100.0

    result = {
        "total_pages": len(page_files),
        "pages_with_metadata": pages_with_metadata,
        "pages_missing_metadata": pages_missing[:5],
        "percentage": round(percentage, 1),
    }

    if pages_missing:
        logger.warning(
            f"Guardrail: {len(pages_missing)} pages missing SEO metadata: "
            f"{pages_missing[:3]}"
        )

    return result


async def validate_tailwind_config(
    sandbox,
    blueprint: Dict[str, Any],
    files: List[str],
) -> Dict[str, Any]:
    """
    Validate that Tailwind config matches the design system.

    Checks that colors and fonts from design_system appear in
    tailwind.config.ts or tailwind.config.js.

    Args:
        sandbox: SandboxManager instance.
        blueprint: Design Agent blueprint.
        files: List of generated file paths.

    Returns:
        Dict with colors_matched, fonts_matched, mismatches.
    """
    design_system = blueprint.get("design_system", {})
    color_palette = design_system.get("color_palette", {})
    typography = design_system.get("typography", {})

    # Find and read tailwind config + layout + globals (fonts may be in any of these)
    tailwind_config = ""
    font_search_content = ""  # Broader search scope for fonts
    for filepath in files:
        if "tailwind.config" in filepath:
            try:
                tailwind_config = await sandbox.read_file(filepath)
                font_search_content += tailwind_config + "\n"
            except Exception:
                pass
        elif filepath.endswith("layout.tsx") or filepath.endswith("layout.ts"):
            try:
                font_search_content += await sandbox.read_file(filepath) + "\n"
            except Exception:
                pass
        elif "globals.css" in filepath:
            try:
                font_search_content += await sandbox.read_file(filepath) + "\n"
            except Exception:
                pass

    if not tailwind_config and not font_search_content:
        return {"status": "no_tailwind_config", "note": "tailwind.config not found in created files"}

    # Check colors
    colors_expected = []
    colors_found = []
    for key, value in color_palette.items():
        if isinstance(value, str) and value.startswith("#"):
            colors_expected.append({"key": key, "value": value})
            if value.lower() in tailwind_config.lower():
                colors_found.append(key)

    # Check fonts (search in tailwind config, layout, and globals)
    fonts_expected = []
    fonts_found = []
    search_blob = (font_search_content or tailwind_config).lower()
    for key in ["heading_font", "body_font"]:
        font = typography.get(key, "")
        if font:
            fonts_expected.append(font)
            if font.lower() in search_blob:
                fonts_found.append(font)

    mismatches = []
    for c in colors_expected:
        if c["key"] not in colors_found:
            mismatches.append(f"Missing color: {c['key']} ({c['value']})")
    for f in fonts_expected:
        if f not in fonts_found:
            mismatches.append(f"Missing font: {f}")

    result = {
        "colors_expected": len(colors_expected),
        "colors_found": len(colors_found),
        "fonts_expected": len(fonts_expected),
        "fonts_found": len(fonts_found),
        "mismatches": mismatches[:10],
    }

    if mismatches:
        logger.warning(f"Guardrail: Tailwind config mismatches: {mismatches[:3]}")

    return result


# ---------------------------------------------------------------------------
# Run All Guardrails
# ---------------------------------------------------------------------------

async def run_all_guardrails(
    sandbox,
    blueprint: Dict[str, Any],
    seo_data: Dict[str, Any],
    content_data: Dict[str, Any],
    files_created: List[str],
) -> Dict[str, Any]:
    """
    Execute all guardrail checks and return combined results.

    All checks are soft — they log warnings but never raise.

    Args:
        sandbox: SandboxManager instance.
        blueprint: Design Agent blueprint.
        seo_data: SEO Agent output.
        content_data: Content Agent output.
        files_created: Files created by the agent.

    Returns:
        Dict with results from each guardrail check.
    """
    results: Dict[str, Any] = {}

    try:
        results["placeholder_scan"] = await scan_for_placeholders(sandbox, files_created)
    except Exception as exc:
        results["placeholder_scan"] = {"error": str(exc)}

    try:
        results["content_embedding"] = await verify_content_embedding(
            sandbox, content_data, files_created
        )
    except Exception as exc:
        results["content_embedding"] = {"error": str(exc)}

    try:
        results["file_count"] = verify_file_count(blueprint, files_created)
    except Exception as exc:
        results["file_count"] = {"error": str(exc)}

    try:
        results["seo_metadata"] = await verify_seo_metadata(sandbox, files_created)
    except Exception as exc:
        results["seo_metadata"] = {"error": str(exc)}

    try:
        results["tailwind_config"] = await validate_tailwind_config(
            sandbox, blueprint, files_created
        )
    except Exception as exc:
        results["tailwind_config"] = {"error": str(exc)}

    # Overall pass/fail summary
    total_checks = len(results)
    passed_checks = sum(
        1 for v in results.values()
        if isinstance(v, dict) and "error" not in v
    )
    results["summary"] = {
        "total_checks": total_checks,
        "passed_checks": passed_checks,
        "status": "pass" if passed_checks == total_checks else "warnings",
    }

    return results


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_content_strings(
    content_data: Dict[str, Any],
    max_samples: int = 20,
) -> List[str]:
    """
    Extract sample content strings from Content Agent output for verification.

    Recursively walks the content data and collects non-trivial strings
    (longer than 10 chars, not URLs or technical values).
    """
    strings: List[str] = []

    def _walk(obj, depth=0):
        if len(strings) >= max_samples or depth > 5:
            return
        if isinstance(obj, dict):
            for key, value in obj.items():
                # Skip technical/non-content keys
                if key in ("type", "schema", "@context", "@type", "url", "href", "src"):
                    continue
                _walk(value, depth + 1)
        elif isinstance(obj, list):
            for item in obj[:10]:
                _walk(item, depth + 1)
        elif isinstance(obj, str):
            # Only include meaningful content strings
            s = obj.strip()
            if (
                len(s) > 10
                and not s.startswith("http")
                and not s.startswith("/")
                and not s.startswith("#")
                and " " in s  # Must contain spaces (real sentences)
            ):
                strings.append(s)

    _walk(content_data)
    return strings[:max_samples]
