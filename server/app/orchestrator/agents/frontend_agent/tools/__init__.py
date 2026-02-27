"""
Frontend Agent Tool Registry
=============================

All 13 tools available to the Frontend Agent, formatted as Anthropic
tool-use schemas for the Claude API.

Tools are organized into 4 categories:
- Filesystem (6): create_file, edit_file, read_file, delete_file, list_directory, search_files
- Terminal (3): run_terminal, start_dev_server, stop_process
- Preview (3): get_preview_url, screenshot_preview, get_browser_errors
- Knowledge (2): search_docs, check_npm_package
"""

from __future__ import annotations

from typing import Any, Dict, List

from .filesystem import FILESYSTEM_TOOLS, execute_filesystem_tool
from .terminal import TERMINAL_TOOLS, execute_terminal_tool
from .preview import PREVIEW_TOOLS, execute_preview_tool
from .knowledge import KNOWLEDGE_TOOLS, execute_knowledge_tool

# Complete tool catalog
ALL_TOOLS: List[Dict[str, Any]] = (
    FILESYSTEM_TOOLS + TERMINAL_TOOLS + PREVIEW_TOOLS + KNOWLEDGE_TOOLS
)

# Tool name → module dispatcher
_TOOL_DISPATCHERS = {
    # Filesystem
    "create_file": execute_filesystem_tool,
    "edit_file": execute_filesystem_tool,
    "read_file": execute_filesystem_tool,
    "delete_file": execute_filesystem_tool,
    "list_directory": execute_filesystem_tool,
    "search_files": execute_filesystem_tool,
    # Terminal
    "run_terminal": execute_terminal_tool,
    "start_dev_server": execute_terminal_tool,
    "stop_process": execute_terminal_tool,
    # Preview
    "get_preview_url": execute_preview_tool,
    "screenshot_preview": execute_preview_tool,
    "get_browser_errors": execute_preview_tool,
    # Knowledge
    "search_docs": execute_knowledge_tool,
    "check_npm_package": execute_knowledge_tool,
}


def get_all_tool_schemas() -> List[Dict[str, Any]]:
    """Return all tool schemas for the Anthropic tool_use API."""
    return ALL_TOOLS


async def execute_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    sandbox,
) -> Dict[str, Any]:
    """
    Dispatch a tool call to the appropriate handler.

    Args:
        tool_name: Name of the tool to execute.
        tool_input: Input parameters from the LLM.
        sandbox: SandboxManager instance.

    Returns:
        Tool execution result dict.

    Raises:
        ValueError: If tool_name is not recognized.
    """
    dispatcher = _TOOL_DISPATCHERS.get(tool_name)
    if dispatcher is None:
        raise ValueError(f"Unknown tool: {tool_name}. Available: {list(_TOOL_DISPATCHERS.keys())}")

    return await dispatcher(tool_name, tool_input, sandbox)


__all__ = ["ALL_TOOLS", "get_all_tool_schemas", "execute_tool"]
