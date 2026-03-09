"""
Frontend Agent Tool Registry — 15 tools across 4 categories.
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

# Auto-build dispatcher: tool_name → executor function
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
    """Return all tool schemas for the Anthropic tool_use API."""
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
