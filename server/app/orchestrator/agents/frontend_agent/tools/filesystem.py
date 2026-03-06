"""
Filesystem Tools
================

6 tools for file operations in the E2B sandbox:
- create_file: Create a new file
- edit_file: Edit an existing file (string replacement)
- read_file: Read file contents
- delete_file: Delete a file
- list_directory: List directory contents
- search_files: Ripgrep search across files
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool Schemas (Anthropic tool_use format)
# ---------------------------------------------------------------------------

FILESYSTEM_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "create_file",
        "description": (
            "Create a new file in the sandbox. The directory will be created "
            "if it does not exist. Use this to create all project files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to project root (e.g. 'src/app/page.tsx')",
                },
                "content": {
                    "type": "string",
                    "description": "The complete file content to write",
                },
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Edit an existing file using string replacement. ALWAYS use read_file "
            "first to get the current content. The old_str must match exactly."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to project root",
                },
                "old_str": {
                    "type": "string",
                    "description": "The exact string to find and replace (must match precisely)",
                },
                "new_str": {
                    "type": "string",
                    "description": "The replacement string",
                },
            },
            "required": ["path", "old_str", "new_str"],
        },
    },
    {
        "name": "read_file",
        "description": (
            "Read file contents from the sandbox. MUST be called before edit_file. "
            "Optionally specify line range for large files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to project root",
                },
                "start_line": {
                    "type": "integer",
                    "description": "Optional 1-based start line number",
                },
                "end_line": {
                    "type": "integer",
                    "description": "Optional 1-based end line number (inclusive)",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "delete_file",
        "description": "Delete a file from the sandbox.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "File path relative to project root",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "list_directory",
        "description": (
            "List files and directories in the sandbox. Excludes node_modules "
            "and .next directories."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Directory path (default: project root)",
                    "default": ".",
                },
                "depth": {
                    "type": "integer",
                    "description": "Max directory depth to recurse (default: 3)",
                    "default": 3,
                },
            },
            "required": [],
        },
    },
    {
        "name": "search_files",
        "description": (
            "Search for a string or regex pattern across project files using ripgrep. "
            "Useful for finding imports, references, or verifying content."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search pattern (string or regex)",
                },
                "glob": {
                    "type": "string",
                    "description": "File glob pattern to search within (default: '**/*.{ts,tsx,js,jsx,css}')",
                    "default": "**/*.{ts,tsx,js,jsx,css}",
                },
            },
            "required": ["query"],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Executor
# ---------------------------------------------------------------------------

async def execute_filesystem_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    sandbox,
) -> Dict[str, Any]:
    """
    Execute a filesystem tool against the sandbox.

    Args:
        tool_name: One of the 6 filesystem tool names.
        tool_input: Parameters from the LLM.
        sandbox: SandboxManager instance.

    Returns:
        Tool result dict.
    """
    try:
        if tool_name == "create_file":
            path = tool_input["path"]
            content = tool_input["content"]
            # Ensure parent directory exists
            parent = "/".join(path.split("/")[:-1])
            if parent:
                await sandbox.run_command(f"mkdir -p {parent}")
            result = await sandbox.write_file(path, content)
            return {
                "status": "success",
                "path": path,
                "size_bytes": result.get("size_bytes", len(content.encode("utf-8"))),
                "message": f"Created {path}",
            }

        elif tool_name == "edit_file":
            path = tool_input["path"]
            old_str = tool_input["old_str"]
            new_str = tool_input["new_str"]
            try:
                result = await sandbox.edit_file(path, old_str, new_str)
                return {
                    "status": "success",
                    "path": path,
                    "message": f"Edited {path}",
                }
            except Exception as edit_exc:
                # old_str not found — return the current file content so the
                # LLM can immediately retry with the correct old_str instead
                # of wasting a separate read_file call.
                try:
                    current = await sandbox.read_file(path)
                    # Truncate to ~6000 chars to stay within context budget
                    if len(current) > 6000:
                        current = current[:6000] + "\n... (truncated)"
                    return {
                        "status": "error",
                        "path": path,
                        "message": (
                            f"edit_file failed: old_str not found in {path}. "
                            f"The current file content is provided below — use it to "
                            f"construct the correct old_str for your next edit_file call."
                        ),
                        "current_content": current,
                    }
                except Exception:
                    return {
                        "status": "error",
                        "path": path,
                        "message": str(edit_exc),
                    }

        elif tool_name == "read_file":
            path = tool_input["path"]
            start_line = tool_input.get("start_line")
            end_line = tool_input.get("end_line")
            content = await sandbox.read_file(path, start_line, end_line)
            return {
                "status": "success",
                "path": path,
                "content": content,
                "lines": len(content.split("\n")),
            }

        elif tool_name == "delete_file":
            path = tool_input["path"]
            result = await sandbox.delete_file(path)
            return {
                "status": "success",
                "path": path,
                "message": f"Deleted {path}",
            }

        elif tool_name == "list_directory":
            path = tool_input.get("path", ".")
            depth = tool_input.get("depth", 3)
            entries = await sandbox.list_directory(path, depth)
            return {
                "status": "success",
                "entries": entries,
                "count": len(entries),
            }

        elif tool_name == "search_files":
            query = tool_input["query"]
            glob = tool_input.get("glob", "**/*.{ts,tsx,js,jsx,css}")
            matches = await sandbox.search_files(query, glob)
            return {
                "status": "success",
                "matches": matches,
                "count": len(matches),
            }

        else:
            return {"status": "error", "error": f"Unknown filesystem tool: {tool_name}"}

    except Exception as exc:
        logger.error(f"Filesystem tool '{tool_name}' failed: {exc}")
        return {
            "status": "error",
            "tool": tool_name,
            "error": str(exc),
        }
