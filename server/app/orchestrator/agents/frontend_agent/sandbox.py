"""
E2B Sandbox Manager
===================

Lifecycle management for the E2B Firecracker microVM used by the
Frontend Agent (and shared with the Backend Agent in parallel mode).

Responsibilities:
- Spin up / tear down E2B sandbox
- Enforce directory-scoped write locks
- Enforce command blocklist
- Global mutex for shared files (package.json, .env)
- Health checking
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Frontend Agent owns these directories (write access)
FRONTEND_WRITE_DIRS = {"src/", "public/"}

# Shared global files requiring mutex
GLOBAL_LOCK_FILES = {
    "package.json",
    ".env",
    ".env.local",
    ".gitignore",
    "tsconfig.json",
    "tailwind.config.ts",
    "tailwind.config.js",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
    "postcss.config.js",
    "postcss.config.mjs",
    "components.json",
}

# Commands that are blocked for security
BLOCKED_COMMAND_PATTERNS = [
    r"rm\s+-rf\s+/",
    r"\bsudo\b",
    r"chmod\s+777",
    r"\bnmap\b",
    r"\bnetcat\b",
    r"\bnc\s+",
    r"\bnpx\b",  # prevent downloading wrong package versions
    r"curl\s+(?!.*(?:registry\.npmjs|cdn\.|fonts\.google))",
    r"wget\s+(?!.*(?:registry\.npmjs|cdn\.|fonts\.google))",
]

_blocked_re = re.compile("|".join(BLOCKED_COMMAND_PATTERNS), re.IGNORECASE)

# E2B sandbox configuration
SANDBOX_CONFIG = {
    "cpu_count": 1,
    "memory_mb": 2048,
    "disk_size_mb": 10240,
    "timeout": 600,  # 10 minutes — must outlive the agent's own timeout
}


class SandboxManager:
    """
    Manages the E2B Firecracker microVM sandbox lifecycle.

    The sandbox provides an isolated Linux environment for:
    - Writing Next.js project files
    - Running pnpm install / pnpm build
    - Starting a dev server for preview capture
    - Running Playwright for screenshots

    Thread-safety: This class is used by a single async agent execution
    and is NOT designed for concurrent access from multiple agents.
    Lock coordination for shared files is handled via Redis.
    """

    def __init__(self, sandbox_id: str | None = None) -> None:
        self._sandbox = None
        self._sandbox_id = sandbox_id
        self._is_alive = False
        self._created_files: list[str] = []
        self._dev_server_process = None
        self._preview_url: str | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def create(self, template: str = "nextjs-developer") -> None:
        """
        Spin up an E2B sandbox with the specified template.

        Args:
            template: E2B sandbox template name. Default uses a
                      pre-configured Next.js development environment.
        """
        try:
            from e2b_code_interpreter import Sandbox
            from app.core.config import settings

            # Get API key from settings (loaded from .env / config)
            api_key = settings.e2b_api_key
            if not api_key:
                raise SandboxError(
                    "E2B_API_KEY is not configured. "
                    "Set it in your .env file or environment variables."
                )

            self._sandbox = await asyncio.to_thread(
                Sandbox.create,
                template=template,
                api_key=api_key,
                metadata={"agent": "frontend"},
                timeout=SANDBOX_CONFIG["timeout"],
                secure=False,
            )
            self._sandbox_id = self._sandbox.sandbox_id
            self._is_alive = True
            logger.info(f"E2B sandbox created: {self._sandbox_id}")

            # Ensure pnpm is available (nextjs-developer template may not have it)
            try:
                pnpm_check = await asyncio.to_thread(
                    self._sandbox.commands.run,
                    "npm install -g pnpm",
                    timeout=60,
                    user="root",
                )
                logger.info(f"pnpm installed (exit_code={pnpm_check.exit_code})")
            except Exception as pnpm_exc:
                logger.warning(f"Failed to install pnpm: {pnpm_exc}")

            # Remove stale .next cache and template pages/ dir (conflicts with app/ router)
            try:
                await asyncio.to_thread(
                    self._sandbox.commands.run,
                    "rm -rf /home/user/.next /home/user/pages && chown -R user:user /home/user",
                    timeout=15,
                    user="root",
                )
                logger.info("Cleaned .next cache and removed template pages/ directory")
            except Exception:
                pass  # Non-critical
        except ImportError:
            logger.warning(
                "e2b not installed. Using mock sandbox. "
                "Install with: pip install e2b"
            )
            self._sandbox = MockSandbox()
            self._sandbox_id = "mock-sandbox"
            self._is_alive = True
        except SandboxError:
            raise
        except Exception as exc:
            logger.error(f"Failed to create E2B sandbox: {exc}")
            raise SandboxError(f"Failed to create sandbox: {exc}") from exc

    async def destroy(self) -> None:
        """Tear down the sandbox and release resources."""
        if self._sandbox is None:
            return

        try:
            if self._dev_server_process:
                await self.stop_process(self._dev_server_process)
                self._dev_server_process = None

            if hasattr(self._sandbox, "kill"):
                await asyncio.to_thread(self._sandbox.kill)
            elif hasattr(self._sandbox, "close"):
                await asyncio.to_thread(self._sandbox.close)

            self._is_alive = False
            logger.info(f"E2B sandbox destroyed: {self._sandbox_id}")
        except Exception as exc:
            logger.error(f"Error destroying sandbox {self._sandbox_id}: {exc}")

    @property
    def is_alive(self) -> bool:
        return self._is_alive and self._sandbox is not None

    @property
    def sandbox_id(self) -> str | None:
        return self._sandbox_id

    @property
    def created_files(self) -> list[str]:
        return list(self._created_files)

    @property
    def preview_url(self) -> str | None:
        return self._preview_url

    # ------------------------------------------------------------------
    # Filesystem Operations
    # ------------------------------------------------------------------

    async def write_file(self, path: str, content: str) -> dict:
        """
        Write a file to the sandbox filesystem.

        Args:
            path: File path relative to project root.
            content: File content.

        Returns:
            Dict with path and size info.

        Raises:
            WriteLockError: If path is outside frontend write scope.
        """
        self._enforce_write_lock(path)
        self._ensure_alive()

        try:
            await asyncio.to_thread(
                self._sandbox.files.write, path, content
            )
            size_bytes = len(content.encode("utf-8"))
            self._created_files.append(path)
            logger.debug(f"File written: {path} ({size_bytes} bytes)")
            return {"path": path, "size_bytes": size_bytes, "status": "created"}
        except Exception as exc:
            raise SandboxError(f"Failed to write file {path}: {exc}") from exc

    async def read_file(
        self, path: str, start_line: int | None = None, end_line: int | None = None
    ) -> str:
        """
        Read a file from the sandbox filesystem.

        Args:
            path: File path relative to project root.
            start_line: Optional 1-based start line.
            end_line: Optional 1-based end line (inclusive).

        Returns:
            File content string.
        """
        self._ensure_alive()

        try:
            content = await asyncio.to_thread(
                self._sandbox.files.read, path
            )
            if start_line is not None or end_line is not None:
                lines = content.split("\n")
                s = (start_line or 1) - 1
                e = end_line or len(lines)
                content = "\n".join(lines[s:e])
            return content
        except Exception as exc:
            raise SandboxError(f"Failed to read file {path}: {exc}") from exc

    async def edit_file(self, path: str, old_str: str, new_str: str) -> dict:
        """
        Edit a file using string replacement.

        Args:
            path: File path relative to project root.
            old_str: Exact string to find and replace.
            new_str: Replacement string.

        Returns:
            Dict with edit status.

        Raises:
            WriteLockError: If path is outside frontend write scope.
            SandboxError: If old_str not found in file.
        """
        self._enforce_write_lock(path)
        self._ensure_alive()

        content = await self.read_file(path)
        if old_str not in content:
            raise SandboxError(
                f"edit_file failed: old_str not found in {path}. "
                f"Always read_file before edit_file."
            )

        new_content = content.replace(old_str, new_str, 1)
        await asyncio.to_thread(
            self._sandbox.files.write, path, new_content
        )
        return {"path": path, "status": "edited", "change_size": len(new_str) - len(old_str)}

    async def delete_file(self, path: str) -> dict:
        """Delete a file from the sandbox."""
        self._enforce_write_lock(path)
        self._ensure_alive()

        try:
            await self.run_command(f"rm -f {path}")
            return {"path": path, "status": "deleted"}
        except Exception as exc:
            raise SandboxError(f"Failed to delete file {path}: {exc}") from exc

    async def list_directory(self, path: str = ".", depth: int = 3) -> list[dict]:
        """
        List directory contents.

        Args:
            path: Directory path (default: project root).
            depth: Max directory depth to recurse.

        Returns:
            List of dicts with name, type, size info.
        """
        self._ensure_alive()

        try:
            result = await self.run_command(
                f"find {path} -maxdepth {depth} -not -path '*/node_modules/*' "
                f"-not -path '*/.next/*' | head -200"
            )
            entries = []
            for line in result.get("stdout", "").strip().split("\n"):
                if line.strip():
                    entries.append({"path": line.strip()})
            return entries
        except Exception as exc:
            raise SandboxError(f"Failed to list directory {path}: {exc}") from exc

    async def search_files(self, query: str, glob: str = "**/*.{ts,tsx,js,jsx,css}") -> list[dict]:
        """
        Search files using ripgrep.

        Args:
            query: Search pattern.
            glob: File glob pattern to search within.

        Returns:
            List of match dicts with file, line, content.
        """
        self._ensure_alive()

        try:
            result = await self.run_command(
                f"rg --json -g '{glob}' '{query}' . 2>/dev/null | head -50"
            )
            matches = []
            for line in result.get("stdout", "").strip().split("\n"):
                if line.strip():
                    matches.append({"raw": line.strip()})
            return matches
        except Exception as exc:
            logger.warning(f"search_files failed: {exc}")
            return []

    # ------------------------------------------------------------------
    # Terminal Operations
    # ------------------------------------------------------------------

    async def run_command(
        self,
        command: str,
        timeout: int = 120,
        cwd: str | None = None,
    ) -> dict:
        """
        Execute a shell command in the sandbox.

        Args:
            command: Shell command string.
            timeout: Max seconds to wait (default 120).
            cwd: Working directory (default: project root).

        Returns:
            Dict with stdout, stderr, exit_code.

        Raises:
            BlockedCommandError: If command matches blocked patterns.
        """
        self._enforce_command_allowed(command)
        self._ensure_alive()

        # Build commands need root to handle .next cache owned by root
        is_build = any(kw in command for kw in ("pnpm build", "npm build", "next build"))
        run_as = "root" if is_build else None

        # If this is a build command, clean .next first (root-owned from dev server)
        if is_build:
            try:
                await asyncio.to_thread(
                    self._sandbox.commands.run,
                    "rm -rf /home/user/.next",
                    timeout=10,
                    user="root",
                )
            except Exception:
                pass

        try:
            kwargs: dict[str, Any] = {"timeout": timeout}
            if cwd:
                kwargs["cwd"] = cwd
            if run_as:
                kwargs["user"] = run_as

            result = await asyncio.to_thread(
                self._sandbox.commands.run,
                command,
                **kwargs,
            )
            return {
                "stdout": getattr(result, "stdout", ""),
                "stderr": getattr(result, "stderr", ""),
                "exit_code": getattr(result, "exit_code", -1),
            }
        except Exception as exc:
            # E2B SDK may raise on non-zero exit codes.
            # Try to extract stdout/stderr from the result object on the exception
            # so the LLM can see the actual build errors.
            result_obj = getattr(exc, "result", None)
            stdout = getattr(result_obj, "stdout", "") if result_obj else ""
            stderr = getattr(result_obj, "stderr", str(exc)) if result_obj else str(exc)
            exit_code = getattr(result_obj, "exit_code", -1) if result_obj else -1

            # If we got a result with stdout, return it normally instead of raising
            if stdout or (result_obj is not None and exit_code != -1):
                logger.warning(
                    f"Command {command!r} exited with code {exit_code}, "
                    f"returning output to LLM for debugging"
                )
                return {
                    "stdout": stdout,
                    "stderr": stderr,
                    "exit_code": exit_code,
                }

            raise SandboxError(f"Command failed: {command!r}: {exc}") from exc

    async def start_dev_server(
        self, command: str = "pnpm dev", port: int = 3000
    ) -> dict:
        """
        Start a long-running dev server process.

        Args:
            command: Server start command.
            port: Port the server listens on.

        Returns:
            Dict with process_id and preview URL.
        """
        self._enforce_command_allowed(command)
        self._ensure_alive()

        try:
            process = await asyncio.to_thread(
                self._sandbox.commands.run,
                command,
                background=True,
            )
            self._dev_server_process = getattr(process, "pid", "dev-server")

            # Wait briefly for server to start
            await asyncio.sleep(3)

            # Get the public URL
            url = None
            if hasattr(self._sandbox, "get_host"):
                hostname = self._sandbox.get_host(port)
                url = f"https://{hostname}"
            else:
                url = f"http://localhost:{port}"

            self._preview_url = url
            return {
                "process_id": str(self._dev_server_process),
                "url": url,
                "port": port,
            }
        except Exception as exc:
            raise SandboxError(f"Failed to start dev server: {exc}") from exc

    async def stop_process(self, process_id: str | int) -> dict:
        """Stop a background process."""
        self._ensure_alive()
        try:
            await self.run_command(f"kill {process_id} 2>/dev/null || true")
            if str(process_id) == str(self._dev_server_process):
                self._dev_server_process = None
                self._preview_url = None
            return {"process_id": str(process_id), "status": "stopped"}
        except Exception as exc:
            logger.warning(f"Failed to stop process {process_id}: {exc}")
            return {"process_id": str(process_id), "status": "error", "error": str(exc)}

    # ------------------------------------------------------------------
    # Preview Operations
    # ------------------------------------------------------------------

    async def get_preview_url(self) -> str | None:
        """Get the public URL for the running dev server."""
        return self._preview_url

    async def screenshot(
        self,
        url: str | None = None,
        viewport: dict | None = None,
    ) -> str | None:
        """
        Capture a screenshot of the preview.

        Note: The nextjs-developer E2B template does not include Python or
        Playwright, so screenshot capture is not available. Returns None
        gracefully.

        Args:
            url: URL to screenshot (default: preview URL).
            viewport: Optional dict with w, h keys.

        Returns:
            None (screenshot not supported on this template).
        """
        target_url = url or self._preview_url
        if not target_url:
            return None

        logger.info(
            f"Screenshot skipped: nextjs-developer template does not have "
            f"Python/Playwright. Preview URL: {target_url}"
        )
        return None

    async def get_browser_errors(self) -> list[dict]:
        """
        Capture JS console errors and network errors from the preview.

        Note: Not available on nextjs-developer template (no Python/Playwright).

        Returns:
            Empty list (not supported on this template).
        """
        if not self._preview_url:
            return []

        logger.info("Browser error capture skipped: no Python/Playwright in sandbox")
        return []

    # ------------------------------------------------------------------
    # Write Lock Enforcement
    # ------------------------------------------------------------------

    def _enforce_write_lock(self, path: str) -> None:
        """
        Ensure the path is within the frontend write scope.

        Frontend Agent can only write to: src/, public/, and global lock files.
        """
        # Strip leading "./" prefix only (not arbitrary . or / chars)
        normalized = path
        while normalized.startswith("./"):
            normalized = normalized[2:]

        # Allow global lock files (these need mutex, handled separately)
        if normalized in GLOBAL_LOCK_FILES:
            return

        # Allow files within write-scoped directories
        for allowed_dir in FRONTEND_WRITE_DIRS:
            if normalized.startswith(allowed_dir):
                return

        raise WriteLockError(
            f"Permission denied: cannot write to '{path}'. "
            f"Frontend Agent write scope: {FRONTEND_WRITE_DIRS | GLOBAL_LOCK_FILES}"
        )

    def _enforce_command_allowed(self, command: str) -> None:
        """Block dangerous commands."""
        if _blocked_re.search(command):
            raise BlockedCommandError(
                f"Command blocked for security reasons: {command!r}"
            )

    def _ensure_alive(self) -> None:
        """Verify the sandbox is still running."""
        if not self.is_alive:
            raise SandboxError("Sandbox is not running. Call create() first.")


# ---------------------------------------------------------------------------
# Mock Sandbox (for development / testing without E2B)
# ---------------------------------------------------------------------------

class MockSandbox:
    """
    In-memory mock of the E2B sandbox for local development and testing.

    Stores files in a dict and simulates command execution.
    """

    def __init__(self) -> None:
        self.filesystem = MockFilesystem()
        self.process = MockProcess()
        self.id = "mock-sandbox-001"

    def kill(self) -> None:
        pass

    def close(self) -> None:
        pass

    def get_hostname(self, port: int) -> str:
        return f"localhost:{port}"


class MockFilesystem:
    """In-memory filesystem for mock sandbox."""

    def __init__(self) -> None:
        self._files: dict[str, str] = {}

    def write(self, path: str, content: str) -> None:
        self._files[path] = content

    def read(self, path: str) -> str:
        if path not in self._files:
            raise FileNotFoundError(f"File not found in mock sandbox: {path}")
        return self._files[path]

    def list(self, path: str = ".") -> list[str]:
        return [p for p in self._files if p.startswith(path.rstrip("/"))]


class MockProcess:
    """Mock process execution for mock sandbox."""

    class MockResult:
        def __init__(self, stdout: str = "", stderr: str = "", exit_code: int = 0):
            self.stdout = stdout
            self.stderr = stderr
            self.exit_code = exit_code

    def start_and_wait(
        self, command: str, timeout: int = 120, cwd: str | None = None
    ) -> "MockProcess.MockResult":
        if "pnpm build" in command:
            return self.MockResult(stdout="Build completed successfully.", exit_code=0)
        if "pnpm install" in command:
            return self.MockResult(stdout="Dependencies installed.", exit_code=0)
        if "pnpm dev" in command:
            return self.MockResult(stdout="Dev server started on port 3000", exit_code=0)
        if command.startswith("find "):
            return self.MockResult(stdout=".\n./src\n./public\n", exit_code=0)
        return self.MockResult(stdout="", exit_code=0)

    def start(self, command: str) -> "MockProcess.MockResult":
        return self.MockResult(stdout="Process started", exit_code=0)


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class SandboxError(Exception):
    """General sandbox error."""
    pass


class WriteLockError(SandboxError):
    """Attempt to write outside the agent's directory scope."""
    pass


class BlockedCommandError(SandboxError):
    """Attempt to run a blocked/dangerous command."""
    pass
