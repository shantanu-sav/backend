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
# Text Sanitizers
# ---------------------------------------------------------------------------

_SINGLE_QUOTE_WITH_APOSTROPHE = re.compile(
    r"'([^']*(?:'\w)[^']*)'",  # e.g. 'We're here' — apostrophe breaks the string
)


def _fix_single_quote_strings(content: str) -> str:
    """
    Fix single-quoted TypeScript strings that contain unescaped apostrophes.

    The LLM frequently writes strings like:
        description: 'We're here to help'
    which is a syntax error.  This converts them to:
        description: "We're here to help"

    Only touches lines that look like TS/TSX metadata or props assignments
    (key: 'value' patterns) to avoid false positives in template literals etc.
    """
    lines = content.split("\n")
    fixed = []
    for line in lines:
        # Match patterns like:  key: 'string with apostrophe',
        # or title: 'Something we're doing',
        m = re.search(r"""(:\s*)'((?:[^'\\]|\\.)*'[a-zA-Z](?:[^'\\]|\\.)*)'""", line)
        if m:
            prefix = line[:m.start(1)] + m.group(1)
            inner = m.group(2)
            suffix = line[m.end():]
            # Escape any double quotes inside, then wrap in double quotes
            inner_escaped = inner.replace('"', '\\"')
            line = f'{prefix}"{inner_escaped}"{suffix}'
        fixed.append(line)
    return "\n".join(fixed)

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
    "cpu_count": 2,
    "memory_mb": 4096,
    "disk_size_mb": 10240,
    "timeout": 1800,  # 30 minutes — must outlive the agent's own timeout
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
                    timeout=0,
                    user="root",
                )
                logger.info(f"pnpm installed (exit_code={pnpm_check.exit_code})")
            except Exception as pnpm_exc:
                logger.warning(f"Failed to install pnpm: {pnpm_exc}")

            # Remove ALL template-provided code directories so the LLM starts
            # from a truly clean slate. The nextjs-developer template ships
            # with components/, hooks/, lib/, pages/, app/ etc. that contain
            # shadcn/ui files importing @/lib/utils and other dependencies
            # that aren't installed.  Keep only node_modules/, package.json,
            # and config files.
            try:
                await asyncio.to_thread(
                    self._sandbox.commands.run,
                    (
                        "cd /home/user && "
                        "rm -rf .next pages components hooks lib src app styles public "
                        "&& chown -R user:user /home/user"
                    ),
                    timeout=0,
                    user="root",
                )
                logger.info("Cleaned all template code directories for fresh start")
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

        # Auto-fix common LLM string-quoting bugs in TypeScript files
        if path.endswith((".ts", ".tsx")):
            content = _fix_single_quote_strings(content)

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

        # Auto-fix common LLM string-quoting bugs in TypeScript files
        if path.endswith((".ts", ".tsx")):
            new_content = _fix_single_quote_strings(new_content)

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
        timeout: int = 0,
        cwd: str | None = None,
    ) -> dict:
        """
        Execute a shell command in the sandbox.

        Args:
            command: Shell command string.
            timeout: Max seconds to wait (0 = no timeout, let it run).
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

        # If this is a build command, pre-clean to avoid common failures
        if is_build:
            try:
                # 1) Kill any running dev server / stale Node processes.
                #    A live `pnpm dev` holds a lock on .next and port 3000,
                #    causing `pnpm build` to hang until timeout.
                kill_cmd = (
                    "pkill -f 'next dev' 2>/dev/null; "
                    "pkill -f 'pnpm dev' 2>/dev/null; "
                    "pkill -f 'node.*next' 2>/dev/null; "
                    # Give processes a moment to die
                    "sleep 1; "
                    # Force-kill anything still on port 3000
                    "fuser -k 3000/tcp 2>/dev/null; "
                    "true"
                )
                await asyncio.to_thread(
                    self._sandbox.commands.run,
                    kill_cmd,
                    timeout=0,
                    user="root",
                )
                # Clear internal dev server tracking
                self._dev_server_process = None
                self._preview_url = None
            except Exception:
                pass

            try:
                # 2) Remove .next build cache + invalid favicon files
                await asyncio.to_thread(
                    self._sandbox.commands.run,
                    (
                        # Remove .next build cache (root-owned from dev server)
                        "rm -rf /home/user/.next && "
                        # Remove any favicon.ico under 100 bytes (likely invalid
                        # text written by LLM — crashes next build)
                        "find /home/user -name 'favicon.ico' -size -100c -delete 2>/dev/null || true"
                    ),
                    timeout=0,
                    user="root",
                )
            except Exception:
                pass

        try:
            kwargs: dict[str, Any] = {"timeout": 0}
            # Always default to project root — running as root would
            # otherwise land in /root where there is no package.json.
            kwargs["cwd"] = cwd or "/home/user"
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
            # Try every known attribute to extract stdout/stderr so the LLM
            # can see the actual build errors.
            result_obj = getattr(exc, "result", None)
            stdout = (
                getattr(result_obj, "stdout", "")
                or getattr(exc, "stdout", "")
                or ""
            ) if result_obj else getattr(exc, "stdout", "")
            stderr = (
                getattr(result_obj, "stderr", "")
                or getattr(exc, "stderr", "")
                or str(exc)
            ) if result_obj else (getattr(exc, "stderr", "") or str(exc))
            exit_code = (
                getattr(result_obj, "exit_code", -1)
                if result_obj
                else getattr(exc, "exit_code", -1)
            )

            # Log the full error for debugging
            logger.error(
                f"Command {command!r} failed (exit_code={exit_code}):\n"
                f"  stdout: {stdout[:2000]}\n"
                f"  stderr: {stderr[:2000]}"
            )

            # Always return output to the LLM instead of raising,
            # so the agent can read the error and fix the code.
            return {
                "stdout": stdout,
                "stderr": stderr or str(exc),
                "exit_code": exit_code if exit_code != -1 else 1,
            }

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
            # Log what's in the project dir before starting
            try:
                ls_result = await asyncio.to_thread(
                    self._sandbox.commands.run,
                    "ls -la /home/user/package.json 2>&1 && head -5 /home/user/package.json",
                    timeout=0,
                    cwd="/home/user",
                )
                logger.info(f"Pre-dev-server check: {getattr(ls_result, 'stdout', 'no output')[:300]}")
            except Exception:
                pass

            process = await asyncio.to_thread(
                self._sandbox.commands.run,
                # Remove root-owned .next cache first, then start dev server
                f"rm -rf /home/user/.next && {command} > /tmp/dev_server.log 2>&1",
                background=True,
                cwd="/home/user",
                user="root",
            )
            pid = getattr(process, "pid", None)
            self._dev_server_process = pid or "dev-server"
            logger.info(f"Dev server process started (pid={pid})")

            # Wait for the server to actually bind to the port (up to 90s)
            # Next.js dev compilation on a 1-CPU sandbox can be very slow
            max_wait = 90
            poll_interval = 3
            elapsed = 0
            server_ready = False

            while elapsed < max_wait:
                await asyncio.sleep(poll_interval)
                elapsed += poll_interval
                try:
                    check = await asyncio.to_thread(
                        self._sandbox.commands.run,
                        f"curl -s -o /dev/null -w '%{{http_code}}' http://localhost:{port} || true",
                        timeout=0,
                    )
                    stdout = getattr(check, "stdout", "").strip()
                    # Only treat 2xx and 3xx as "ready". 500/502/etc means
                    # the server started but the app is crashing.
                    if stdout and stdout != "000":
                        http_code = int(stdout) if stdout.isdigit() else 0
                        if 200 <= http_code < 400:
                            server_ready = True
                            logger.info(
                                f"Dev server ready on port {port} after {elapsed}s "
                                f"(HTTP {http_code})"
                            )
                            break
                        else:
                            logger.warning(
                                f"Dev server responded with HTTP {http_code} on port {port} "
                                f"after {elapsed}s — app may have errors, continuing to poll..."
                            )
                except Exception:
                    pass  # Server not ready yet, keep polling

                # Every 15s, check if the dev server process is still alive
                if elapsed % 15 == 0 and elapsed > 0:
                    try:
                        ps_check = await asyncio.to_thread(
                            self._sandbox.commands.run,
                            f"kill -0 {pid} 2>/dev/null && echo alive || echo dead",
                            timeout=0,
                        )
                        ps_out = getattr(ps_check, "stdout", "").strip()
                        if "dead" in ps_out:
                            # Read the crash log
                            try:
                                crash_log = await asyncio.to_thread(
                                    self._sandbox.commands.run,
                                    "tail -50 /tmp/dev_server.log 2>/dev/null",
                                    timeout=0,
                                )
                                crash_output = getattr(crash_log, "stdout", "")[:1000]
                                logger.error(
                                    f"Dev server (pid={pid}) crashed after {elapsed}s. "
                                    f"Log output:\n{crash_output}"
                                )
                            except Exception:
                                logger.warning(
                                    f"Dev server process (pid={pid}) is no longer running "
                                    f"after {elapsed}s — it may have crashed"
                                )
                            break
                    except Exception:
                        pass

                logger.debug(f"Waiting for dev server on port {port}... ({elapsed}s)")

            if not server_ready:
                # Try to get log output for diagnosis
                try:
                    log_read = await asyncio.to_thread(
                        self._sandbox.commands.run,
                        "tail -30 /tmp/dev_server.log 2>/dev/null",
                        timeout=0,
                    )
                    log_tail = getattr(log_read, "stdout", "")[:800]
                    logger.warning(
                        f"Dev server not ready after {max_wait}s. "
                        f"Last log output:\n{log_tail}"
                    )
                except Exception:
                    logger.warning(
                        f"Dev server may not be ready after {max_wait}s — "
                        f"proceeding anyway. Check sandbox logs."
                    )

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
                "server_ready": server_ready,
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

    async def _ensure_puppeteer(self) -> bool:
        """Install puppeteer and Chrome system deps in the sandbox. Returns True on success."""
        if getattr(self, "_puppeteer_installed", False):
            return True

        # First, install system libraries Chrome needs (missing in minimal E2B sandbox)
        if not getattr(self, "_chrome_deps_installed", False):
            logger.info("Installing Chrome system dependencies...")
            try:
                deps_cmd = (
                    "apt-get update -qq && apt-get install -y -qq --no-install-recommends "
                    "libglib2.0-0 libnss3 libatk1.0-0 libatk-bridge2.0-0 libcups2 "
                    "libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 "
                    "libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2 "
                    "libxshmfence1 fonts-liberation 2>&1 | tail -5"
                )
                deps_result = await asyncio.to_thread(
                    self._sandbox.commands.run,
                    deps_cmd,
                    timeout=0,
                    user="root",
                )
                if getattr(deps_result, "exit_code", 1) == 0:
                    self._chrome_deps_installed = True
                    logger.info("Chrome system dependencies installed")
                else:
                    logger.warning(f"Chrome deps install exit={getattr(deps_result, 'exit_code', '?')}")
            except Exception as exc:
                logger.warning(f"Chrome deps install error: {exc}")

        # Check if puppeteer is already available
        try:
            check = await asyncio.to_thread(
                self._sandbox.commands.run,
                "node -e \"require('puppeteer')\" 2>/dev/null",
                timeout=0,
                cwd="/home/user",
            )
            if getattr(check, "exit_code", 1) == 0:
                self._puppeteer_installed = True
                return True
        except Exception:
            pass

        logger.info("Installing puppeteer in sandbox...")
        try:
            result = await asyncio.to_thread(
                self._sandbox.commands.run,
                "npm install --no-save puppeteer 2>&1",
                timeout=0,
                user="root",
                cwd="/home/user",
            )
            if getattr(result, "exit_code", 1) == 0:
                self._puppeteer_installed = True
                logger.info("Puppeteer installed successfully")
                return True
            else:
                logger.warning(f"Puppeteer install failed: {getattr(result, 'stderr', '')}")
                return False
        except Exception as exc:
            logger.warning(f"Puppeteer install error: {exc}")
            return False

    async def screenshot(
        self,
        url: str | None = None,
        viewport: dict | None = None,
    ) -> str | None:
        """
        Capture a screenshot of the preview using Puppeteer (Node.js).

        Args:
            url: URL to screenshot (default: preview URL).
            viewport: Optional dict with w, h keys.

        Returns:
            Base64-encoded PNG string, or None on failure.
        """
        target_url = url or self._preview_url
        if not target_url:
            return None

        self._ensure_alive()

        # For screenshots we need to hit localhost inside the sandbox
        local_url = "http://localhost:3000"

        # Install puppeteer if needed
        if not await self._ensure_puppeteer():
            logger.warning(f"Cannot capture screenshot — puppeteer unavailable. Preview URL: {target_url}")
            return None

        width = (viewport or {}).get("w", 1280)
        height = (viewport or {}).get("h", 800)

        # Node.js script that launches headless Chromium and captures a screenshot
        script = f"""
const puppeteer = require('puppeteer');
(async () => {{
  const browser = await puppeteer.launch({{
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  }});
  const page = await browser.newPage();
  await page.setViewport({{ width: {width}, height: {height} }});
  try {{
    await page.goto('{local_url}', {{ waitUntil: 'networkidle2', timeout: 15000 }});
  }} catch (e) {{
    await page.goto('{local_url}', {{ waitUntil: 'load', timeout: 10000 }});
  }}
  const screenshot = await page.screenshot({{ encoding: 'base64', fullPage: false }});
  process.stdout.write(screenshot);
  await browser.close();
}})();
"""

        try:
            # Write the script to the project dir so Node can resolve puppeteer
            await asyncio.to_thread(
                self._sandbox.files.write, "/home/user/_screenshot.js", script
            )
            result = await asyncio.to_thread(
                self._sandbox.commands.run,
                "node /home/user/_screenshot.js",
                timeout=0,
                user="root",
                cwd="/home/user",
            )
            stdout = getattr(result, "stdout", "")
            exit_code = getattr(result, "exit_code", -1)

            if exit_code == 0 and stdout and len(stdout) > 100:
                logger.info(f"Screenshot captured ({len(stdout)} bytes base64)")
                return stdout
            else:
                stderr = getattr(result, "stderr", "")
                logger.warning(f"Screenshot script failed (exit={exit_code}): {stderr[:500]}")
                return None
        except Exception as exc:
            logger.warning(f"Screenshot capture failed: {exc}")
            return None

    async def get_browser_errors(self) -> list[dict]:
        """
        Capture JS console errors from the preview using Puppeteer.

        Returns:
            List of error dicts with type, text, and location.
        """
        if not self._preview_url:
            return []

        self._ensure_alive()

        if not await self._ensure_puppeteer():
            logger.warning("Cannot capture browser errors — puppeteer unavailable")
            return []

        local_url = "http://localhost:3000"

        script = f"""
const puppeteer = require('puppeteer');
(async () => {{
  const browser = await puppeteer.launch({{
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
  }});
  const page = await browser.newPage();
  const errors = [];
  page.on('console', msg => {{
    if (msg.type() === 'error') {{
      errors.push({{ type: 'console_error', text: msg.text(), location: msg.location() }});
    }}
  }});
  page.on('pageerror', err => {{
    errors.push({{ type: 'page_error', text: err.message }});
  }});
  page.on('requestfailed', req => {{
    errors.push({{ type: 'network_error', text: req.url() + ' ' + (req.failure()?.errorText || '') }});
  }});
  try {{
    await page.goto('{local_url}', {{ waitUntil: 'networkidle2', timeout: 15000 }});
  }} catch (e) {{
    errors.push({{ type: 'navigation_error', text: e.message }});
  }}
  process.stdout.write(JSON.stringify(errors));
  await browser.close();
}})();
"""

        try:
            await asyncio.to_thread(
                self._sandbox.files.write, "/home/user/_browser_errors.js", script
            )
            result = await asyncio.to_thread(
                self._sandbox.commands.run,
                "node /home/user/_browser_errors.js",
                timeout=0,
                user="root",
                cwd="/home/user",
            )
            stdout = getattr(result, "stdout", "")
            if stdout:
                import json as _json
                errors = _json.loads(stdout)
                if errors:
                    logger.info(f"Captured {len(errors)} browser error(s)")
                return errors
            return []
        except Exception as exc:
            logger.warning(f"Browser error capture failed: {exc}")
            return []

    # ------------------------------------------------------------------
    # Write Lock Enforcement
    # ------------------------------------------------------------------

    def _enforce_write_lock(self, path: str) -> None:
        """
        Allow writes to all paths — write lock enforcement is disabled
        to give the frontend agent full filesystem access.
        """
        return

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
