"""
Frontend Agent Tool Registry.

All 15 tools are importable and executable, but only 6 essential tools
are exposed to the LLM to reduce schema tokens and prevent bad decisions.

KEPT (6):  write_files_batch, read_file, edit_file, list_directory,
           apply_patch_set, run_terminal
CUT  (9):  create_file, delete_file, search_files,
           start_dev_server, stop_process,
           get_preview_url, screenshot_preview, get_browser_errors,
           search_docs, check_npm_package
"""

from __future__ import annotations

from typing import Any, Dict, List

from .filesystem import FILESYSTEM_TOOLS, execute_filesystem_tool
from .terminal import TERMINAL_TOOLS, execute_terminal_tool
from .preview import PREVIEW_TOOLS, execute_preview_tool
from .knowledge import KNOWLEDGE_TOOLS, execute_knowledge_tool

# ── 6 tools the LLM is allowed to call ──────────────────────────────
_ENABLED_TOOLS = {
    "write_files_batch",
    "read_file",
    "edit_file",
    "list_directory",
    "apply_patch_set",
    "run_terminal",
}

# Complete catalog (all tools kept for execution if needed internally)
_ALL_TOOLS: List[Dict[str, Any]] = (
    FILESYSTEM_TOOLS + TERMINAL_TOOLS + PREVIEW_TOOLS + KNOWLEDGE_TOOLS
)

# Only enabled tools get sent to the LLM as schemas
ALL_TOOLS: List[Dict[str, Any]] = [
    t for t in _ALL_TOOLS if t["name"] in _ENABLED_TOOLS
]

# Auto-build dispatcher: tool_name → executor function
# (keeps ALL tools dispatchable — executor still handles them if called
#  programmatically e.g. react_executor calling start_dev_server internally)
_CATEGORY_MAP = [
    (FILESYSTEM_TOOLS, execute_filesystem_tool),
    (TERMINAL_TOOLS, execute_terminal_tool),
    (PREVIEW_TOOLS, execute_preview_tool),
    (KNOWLEDGE_TOOLS, execute_knowledge_tool),
]
_TOOL_DISPATCHERS = {
    tool["name"]: executor
    for tools, executor in _CATEGORY_MAP
    for tool in tools
}


def get_all_tool_schemas() -> List[Dict[str, Any]]:
    """Return only the enabled tool schemas for the Anthropic tool_use API."""
    return ALL_TOOLS


async def execute_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    sandbox,
) -> Dict[str, Any]:
    """Dispatch a tool call to the appropriate handler."""
    dispatcher = _TOOL_DISPATCHERS.get(tool_name)
    if dispatcher is None:
        raise ValueError(f"Unknown tool: {tool_name}. Available: {list(_TOOL_DISPATCHERS.keys())}")
    return await dispatcher(tool_name, tool_input, sandbox)


__all__ = ["ALL_TOOLS", "get_all_tool_schemas", "execute_tool"]
