"""
Terminal Tools — 3 tools for command execution in the E2B sandbox.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tool Schemas
# ---------------------------------------------------------------------------

TERMINAL_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "run_terminal",
        "description": (
            "Execute a shell command in the sandbox. Use for: pnpm install, "
            "pnpm build, mkdir, etc. ALWAYS use 'pnpm' (never npm/npx). "
            "Do NOT prefix with 'cd .' or 'cd /home/user'. The working "
            "directory is already the project root (/home/user). "
            "Commands run without a timeout — they complete naturally."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Shell command to execute (e.g. 'pnpm install', 'pnpm build'). Always use pnpm, never npm or npx.",
                },
            },
            "required": ["command"],
        },
    },
    {
        "name": "start_dev_server",
        "description": (
            "Start a long-running dev server process (e.g. 'pnpm dev'). "
            "Returns a preview URL for screenshots. Only start this after "
            "a successful build."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Server start command (default: 'pnpm dev')",
                    "default": "pnpm dev",
                },
                "port": {
                    "type": "integer",
                    "description": "Port the server listens on (default: 3000)",
                    "default": 3000,
                },
            },
            "required": [],
        },
    },
    {
        "name": "stop_process",
        "description": "Stop a background process by its process ID.",
        "input_schema": {
            "type": "object",
            "properties": {
                "process_id": {
                    "type": "string",
                    "description": "The process ID returned by start_dev_server",
                },
            },
            "required": ["process_id"],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Executor
# ---------------------------------------------------------------------------

async def execute_terminal_tool(
    tool_name: str,
    tool_input: Dict[str, Any],
    sandbox,
) -> Dict[str, Any]:
    """Execute a terminal tool against the sandbox."""
    try:
        if tool_name == "run_terminal":
            command = tool_input["command"]

            start_time = time.time()
            result = await sandbox.run_command(command, timeout=0)
            duration_ms = int((time.time() - start_time) * 1000)
            
            # Log timing for install and build commands
            cmd_lower = command.lower()
            if "install" in cmd_lower:
                logger.info(f"pnpm install completed in {duration_ms}ms")
            elif "build" in cmd_lower:
                success = result.get("exit_code") == 0
                status = "SUCCESS" if success else "FAILED"
                logger.info(f"pnpm build {status} in {duration_ms}ms")
            
            return {
                "status": "success" if result.get("exit_code") == 0 else "error",
                "stdout": result.get("stdout", ""),
                "stderr": result.get("stderr", ""),
                "exit_code": result.get("exit_code", -1),
            }

        elif tool_name == "start_dev_server":
            command = tool_input.get("command", "pnpm dev")
            port = tool_input.get("port", 3000)
            result = await sandbox.start_dev_server(command, port)
            return {
                "status": "success",
                "process_id": result.get("process_id"),
                "url": result.get("url"),
                "port": result.get("port"),
                "message": f"Dev server started on port {port}",
            }

        elif tool_name == "stop_process":
            process_id = tool_input["process_id"]
            result = await sandbox.stop_process(process_id)
            return {
                "status": "success",
                "process_id": process_id,
                "message": f"Process {process_id} stopped",
            }

        else:
            return {"status": "error", "error": f"Unknown terminal tool: {tool_name}"}

    except Exception as exc:
        logger.error(f"Terminal tool '{tool_name}' failed: {exc}")
        return {
            "status": "error",
            "tool": tool_name,
            "error": str(exc),
        }
