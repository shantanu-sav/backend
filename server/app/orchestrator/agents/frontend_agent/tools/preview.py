"""
Preview Tools
=============

3 tools for visual verification of the generated site:
- get_preview_url: Get the public URL for the running dev server
- screenshot_preview: Capture a screenshot via headless Playwright
- get_browser_errors: Capture JS console errors and network errors
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool Schemas
# ---------------------------------------------------------------------------

PREVIEW_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "get_preview_url",
        "description": (
            "Get the public URL for the running dev server. Must call "
            "start_dev_server first. Returns the URL for use with "
            "screenshot_preview."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "screenshot_preview",
        "description": (
            "Capture a screenshot of the running site using headless Playwright. "
            "Returns a base64-encoded PNG image. Use to visually verify layout, "
            "colors, and content. Requires a running dev server."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "URL to screenshot (default: preview URL from dev server)",
                },
                "viewport": {
                    "type": "object",
                    "description": "Viewport size",
                    "properties": {
                        "w": {"type": "integer", "description": "Width in pixels (default: 1280)"},
                        "h": {"type": "integer", "description": "Height in pixels (default: 720)"},
                    },
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_browser_errors",
        "description": (
            "Capture JavaScript console errors, React errors, and network "
            "errors from the running site. Use after starting the dev server "
            "to check for runtime issues that pnpm build wouldn't catch."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Executor
# ---------------------------------------------------------------------------

async def execute_preview_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    sandbox,
) -> Dict[str, Any]:
    """
    Execute a preview tool against the sandbox.

    Args:
        tool_name: One of the 3 preview tool names.
        tool_input: Parameters from the LLM.
        sandbox: SandboxManager instance.

    Returns:
        Tool result dict.
    """
    try:
        if tool_name == "get_preview_url":
            url = await sandbox.get_preview_url()
            if url:
                return {"status": "success", "url": url}
            return {
                "status": "error",
                "error": "No preview URL available. Start the dev server first with start_dev_server.",
            }

        elif tool_name == "screenshot_preview":
            url = tool_input.get("url")
            viewport = tool_input.get("viewport")
            image_base64 = await sandbox.screenshot(url=url, viewport=viewport)
            if image_base64:
                return {
                    "status": "success",
                    "image_base64": image_base64,
                    "format": "png",
                    "message": "Screenshot captured successfully",
                }
            return {
                "status": "error",
                "error": "Failed to capture screenshot. Ensure the dev server is running.",
            }

        elif tool_name == "get_browser_errors":
            errors = await sandbox.get_browser_errors()
            return {
                "status": "success",
                "errors": errors,
                "count": len(errors),
                "message": f"Found {len(errors)} browser errors" if errors else "No browser errors detected",
            }

        else:
            return {"status": "error", "error": f"Unknown preview tool: {tool_name}"}

    except Exception as exc:
        logger.error(f"Preview tool '{tool_name}' failed: {exc}")
        return {
            "status": "error",
            "tool": tool_name,
            "error": str(exc),
        }
