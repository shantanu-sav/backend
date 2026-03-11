"""
Filesystem Tools — 6 tools for file operations in the E2B sandbox.
"""

from __future__ import annotations

import logging
import time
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
    {
        "name": "write_files_batch",
        "description": (
            "Create multiple files at once. Much faster than calling create_file "
            "repeatedly. Directories are created automatically. Use this when "
            "you need to create 2 or more files."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "files": {
                    "type": "array",
                    "description": "Array of files to create",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "File path relative to project root",
                            },
                            "content": {
                                "type": "string",
                                "description": "Complete file content",
                            },
                        },
                        "required": ["path", "content"],
                    },
                },
            },
            "required": ["files"],
        },
    },
    {
        "name": "apply_patch_set",
        "description": (
            "Apply multiple string-replacement edits across one or more files "
            "in a single call. Ideal for fixing build errors across several files. "
            "Each patch does an exact string replacement (like edit_file). "
            "Use read_file first to get the current content."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "patches": {
                    "type": "array",
                    "description": "Array of patches to apply",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "File path relative to project root",
                            },
                            "old_str": {
                                "type": "string",
                                "description": "Exact string to find",
                            },
                            "new_str": {
                                "type": "string",
                                "description": "Replacement string",
                            },
                        },
                        "required": ["path", "old_str", "new_str"],
                    },
                },
            },
            "required": ["patches"],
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
    """Execute a filesystem tool against the sandbox."""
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

        elif tool_name == "write_files_batch":
            files = tool_input["files"]
            # LLM sometimes sends files as a JSON string instead of a list —
            # deserialize it gracefully.
            if isinstance(files, str):
                import json as _json
                try:
                    files = _json.loads(files)
                except _json.JSONDecodeError:
                    return {
                        "status": "error",
                        "error": "write_files_batch: 'files' must be a list of {path, content} objects, got unparseable string",
                    }
            start_time = time.time()
            result = await sandbox.write_files_batch(files)
            duration_ms = int((time.time() - start_time) * 1000)
            file_count = len(files)
            logger.info(
                f"Code generation: write_files_batch completed - {file_count} files in {duration_ms}ms"
            )
            return result

        elif tool_name == "apply_patch_set":
            patches = tool_input["patches"]
            start_time = time.time()
            applied = []
            errors = []
            for patch in patches:
                try:
                    await sandbox.edit_file(
                        patch["path"], patch["old_str"], patch["new_str"]
                    )
                    applied.append(patch["path"])
                except Exception as patch_exc:
                    errors.append({"path": patch["path"], "error": str(patch_exc)})
            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                f"Code generation: apply_patch_set completed - {len(applied)} files patched in {duration_ms}ms"
            )
            return {
                "status": "success" if not errors else "partial",
                "files_patched": applied,
                "count": len(applied),
                "errors": errors,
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
