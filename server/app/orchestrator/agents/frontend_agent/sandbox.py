"""
E2B Sandbox Manager — Lifecycle management for the E2B Firecracker microVM.
Handles sandbox creation/teardown, filesystem ops, command execution,
write-lock enforcement, and preview capture.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Text Sanitizers
# ---------------------------------------------------------------------------

_SINGLE_QUOTE_WITH_APOSTROPHE = re.compile(
    r"'([^']*(?:'\w)[^']*)'",  # e.g. 'We're here' — apostrophe breaks the string
)


def _fix_single_quote_strings(content: str) -> str:
    """Fix single-quoted TS strings with unescaped apostrophes by converting to double quotes."""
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
    """Manages the E2B Firecracker microVM sandbox lifecycle."""

    def __init__(self, sandbox_id: str | None = None) -> None:
        self._sandbox = None
        self._sandbox_id = sandbox_id
        self._is_alive = False
        self._created_files: list[str] = []
        self._dev_server_process = None
        self._preview_url: str | None = None
        self._dev_server_port: int | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def create(self, template: str = "nextjs-developer") -> None:
        """Spin up an E2B sandbox with the specified template."""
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

            # Combined setup: install pnpm + clean template dirs in one command
            # (saves ~1-2s vs two sequential API calls)
            try:
                setup_cmd = (
                    "npm install -g pnpm 2>/dev/null; "
                    "cd /home/user && "
                    "rm -rf .next pages components hooks lib src app styles public && "
                    "chown -R user:user /home/user && "
                    "echo 'NEXT_TELEMETRY_DISABLED=1' >> /home/user/.env.local"
                )
                setup_result = await asyncio.to_thread(
                    self._sandbox.commands.run,
                    setup_cmd,
                    timeout=0,
                    user="root",
                )
                logger.info(
                    f"pnpm installed + template cleaned "
                    f"(exit_code={setup_result.exit_code})"
                )
            except Exception as setup_exc:
                logger.warning(f"Setup command partial failure: {setup_exc}")
                # Non-critical — pnpm may already exist, cleanup is best-effort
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
        """Write a file to the sandbox filesystem."""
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

    async def ensure_directories(self, paths: List[str]) -> None:
        """Create all unique parent directories in a single shell command."""
        self._ensure_alive()
        dirs = sorted({"/".join(p.split("/")[:-1]) for p in paths if "/" in p})
        if dirs:
            await self.run_command(f"mkdir -p {' '.join(dirs)}")

    async def write_files_batch(
        self, files: List[Dict[str, str]]
    ) -> Dict[str, Any]:
        """Write multiple files in ONE shot inside the sandbox.

        Instead of making N separate E2B API calls (each ~100-300ms),
        this sends a base64-encoded JSON payload and runs a single
        Node.js script inside the VM to write all files locally.
        Total: 2 API calls regardless of file count.

        Args:
            files: List of {"path": "...", "content": "..."} dicts.

        Returns:
            Summary dict with files_written list.
        """
        self._ensure_alive()
        paths = [f["path"] for f in files]

        # Enforce write-lock on every path before writing
        for p in paths:
            self._enforce_write_lock(p)

        # Pre-process: apply TS string-quoting fix on the host side
        processed = []
        for f in files:
            content = f["content"]
            if f["path"].endswith((".ts", ".tsx")):
                content = _fix_single_quote_strings(content)
            processed.append({"p": f["path"], "c": base64.b64encode(content.encode("utf-8")).decode("ascii")})

        payload_json = json.dumps(processed)
        t0 = time.time()

        # 1) Upload the payload to the sandbox (single API call)
        await asyncio.to_thread(
            self._sandbox.files.write, "/tmp/_batch_payload.json", payload_json
        )

        # 2) Run a Node script *inside* the sandbox that reads the payload
        #    and writes all files locally — instant local I/O, zero extra API calls.
        node_script = (
            "const fs=require('fs'),path=require('path');"
            "const files=JSON.parse(fs.readFileSync('/tmp/_batch_payload.json','utf8'));"
            "const results=[];"
            "files.forEach(f=>{"
            "  const dir=path.dirname(f.p);"
            "  fs.mkdirSync(dir,{recursive:true});"
            "  const buf=Buffer.from(f.c,'base64');"
            "  fs.writeFileSync(f.p,buf);"
            "  results.push({path:f.p,size:buf.length});"
            "});" 
            "fs.unlinkSync('/tmp/_batch_payload.json');"
            "console.log(JSON.stringify({ok:true,count:results.length,files:results}));"
        )

        result = await asyncio.to_thread(
            self._sandbox.commands.run,
            f"node -e \"{node_script}\"",
            timeout=0,
            cwd="/home/user",
        )

        elapsed_ms = int((time.time() - t0) * 1000)
        stdout = getattr(result, "stdout", "") or ""
        exit_code = getattr(result, "exit_code", -1)

        written = []
        errors = []

        if exit_code == 0:
            try:
                out = json.loads(stdout.strip())
                written = [f["path"] for f in out.get("files", [])]
            except (json.JSONDecodeError, KeyError):
                written = paths  # Fallback: assume all written
        else:
            stderr = getattr(result, "stderr", "") or ""
            logger.error(f"Batch write script failed (exit {exit_code}): {stderr[:1000]}")
            errors.append({"error": stderr[:500]})

        # Track created files for the sandbox
        self._created_files.extend(written)
        logger.info(f"Batch wrote {len(written)}/{len(files)} files in {elapsed_ms}ms")

        return {
            "status": "success" if not errors else "partial",
            "files_written": written,
            "count": len(written),
            "errors": errors,
        }

    async def read_file(
        self, path: str, start_line: int | None = None, end_line: int | None = None
    ) -> str:
        """Read a file from the sandbox (optionally a line range)."""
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
        """Edit a file using exact string replacement."""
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
        """List directory contents (excludes node_modules/.next)."""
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
        """Search files using ripgrep."""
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
        """Execute a shell command. Returns dict with stdout, stderr, exit_code."""
        self._enforce_command_allowed(command)
        self._ensure_alive()

        # Build commands need root to handle .next cache owned by root
        is_build = any(kw in command for kw in ("pnpm build", "npm build", "next build"))
        run_as = "root" if is_build else None

        # If this is a build command, pre-clean to avoid common failures
        if is_build:
            try:
                # Combined pre-build cleanup (single command = single API call):
                # 1) Kill any running dev server / stale Node processes
                # 2) Remove .next build cache + invalid favicon files
                pre_clean_cmd = (
                    "pkill -f 'next dev' 2>/dev/null; "
                    "pkill -f 'pnpm dev' 2>/dev/null; "
                    "pkill -f 'node.*next' 2>/dev/null; "
                    "fuser -k 3000/tcp 2>/dev/null; "
                    "rm -rf /home/user/.next; "
                    "find /home/user -name 'favicon.ico' -size -100c -delete 2>/dev/null; "
                    "true"
                )
                await asyncio.to_thread(
                    self._sandbox.commands.run,
                    pre_clean_cmd,
                    timeout=0,
                    user="root",
                )
                # Clear internal dev server tracking
                self._dev_server_process = None
                self._preview_url = None
                self._dev_server_port = None
            except Exception:
                pass

            # Inject build-acceleration environment variables:
            # - NEXT_TELEMETRY_DISABLED: skip telemetry check (~1-2s)
            # - NODE_ENV=production: ensure production optimizations
            # The actual eslint/typescript skip is in next.config.js
            # (prompt instructs LLM to add ignoreDuringBuilds flags)
            command = (
                "NEXT_TELEMETRY_DISABLED=1 "
                "NODE_OPTIONS='--max-old-space-size=3072' "
                + command
            )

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
            # Extract output from the exception (E2B SDK may raise on non-zero exit)
            result_obj = getattr(exc, "result", None)
            stdout = getattr(result_obj, "stdout", None) or getattr(exc, "stdout", "") or ""
            stderr = getattr(result_obj, "stderr", None) or getattr(exc, "stderr", "") or str(exc)
            exit_code = getattr(result_obj, "exit_code", None) or getattr(exc, "exit_code", -1)

            logger.error(
                f"Command {command!r} failed (exit_code={exit_code}):\n"
                f"  stdout: {stdout[:2000]}\n  stderr: {stderr[:2000]}"
            )

            return {
                "stdout": stdout,
                "stderr": stderr,
                "exit_code": exit_code if exit_code != -1 else 1,
            }

    async def start_dev_server(
        self, command: str = "pnpm dev", port: int = 3000
    ) -> dict:
        """Start a long-running dev server, wait for it to bind, return preview URL."""
        self._enforce_command_allowed(command)
        self._ensure_alive()

        try:
            # Generate a random port to avoid EADDRINUSE conflicts
            # Range: 3000-3999 for dev servers
            import random
            random_port = random.randint(3000, 3999)
            logger.info(f"Allocating random port {random_port} for dev server to avoid port conflicts")
            
            # ── Pre-flight: verify .next/BUILD_ID exists for production server ──
            # `pnpm start` / `next start` requires a completed production build.
            # If BUILD_ID is missing (partial build, permission issue, etc.),
            # fall back to `pnpm dev` which compiles on-the-fly.
            # Support monorepo structures by checking multiple locations.
            working_directory = "/home/user"  # Default to root
            
            if "start" in command:
                # Check multiple possible BUILD_ID locations (monorepo support)
                build_id_locations = [
                    "/home/user/.next/BUILD_ID",          # Root-level Next.js project
                    "/home/user/client/.next/BUILD_ID",   # Common monorepo pattern
                    "/home/user/app/.next/BUILD_ID",      # Alternative monorepo pattern
                    "/home/user/frontend/.next/BUILD_ID", # Another common pattern
                ]
                
                build_id_found = False
                for location in build_id_locations:
                    try:
                        bid_check = await asyncio.to_thread(
                            self._sandbox.commands.run,
                            f"cat {location} 2>&1",
                            timeout=0,
                            cwd="/home/user",
                        )
                        bid_out = getattr(bid_check, "stdout", "").strip()
                        bid_exit = getattr(bid_check, "exit_code", -1)
                        
                        if bid_exit == 0 and bid_out and "No such file" not in bid_out:
                            logger.info(f"BUILD_ID verified at {location}: {bid_out[:20]}")
                            build_id_found = True
                            # Extract working directory from BUILD_ID location
                            # /home/user/client/.next/BUILD_ID -> /home/user/client
                            working_directory = location.replace("/.next/BUILD_ID", "")
                            logger.info(f"Using working directory: {working_directory}")
                            break
                    except Exception:
                        continue
                
                if not build_id_found:
                    logger.warning(
                        f"BUILD_ID not found in any location (checked {len(build_id_locations)} paths). "
                        f"Falling back to 'pnpm dev'."
                    )
                    command = "pnpm dev"
            
            # ── Detect working directory for dev mode or when start command failed ──
            # For monorepo projects, find the directory with Next.js dependencies
            if working_directory == "/home/user" and "dev" in command:
                try:
                    # Check for package.json with Next.js in common subdirectories
                    check_dirs = ["client", "app", "frontend", "web"]
                    for subdir in check_dirs:
                        pkg_path = f"/home/user/{subdir}/package.json"
                        pkg_check = await asyncio.to_thread(
                            self._sandbox.commands.run,
                            f"test -f {pkg_path} && grep -q 'next' {pkg_path} && echo 'found' || echo 'not-found'",
                            timeout=0,
                            cwd="/home/user",
                        )
                        if "found" in getattr(pkg_check, "stdout", ""):
                            working_directory = f"/home/user/{subdir}"
                            logger.info(f"Detected Next.js project in subdirectory: {working_directory}")
                            break
                except Exception:
                    pass  # Keep default working_directory

            # Log what's in the project dir before starting
            try:
                ls_result = await asyncio.to_thread(
                    self._sandbox.commands.run,
                    f"ls -la {working_directory}/package.json 2>&1 && head -5 {working_directory}/package.json",
                    timeout=0,
                    cwd="/home/user",
                )
                logger.info(f"Pre-dev-server check: {getattr(ls_result, 'stdout', 'no output')[:300]}")
            except Exception:
                pass

            process = await asyncio.to_thread(
                self._sandbox.commands.run,
                f"PORT={random_port} {command} > /tmp/dev_server.log 2>&1",
                background=True,
                cwd=working_directory,
                user="root",
            )
            pid = getattr(process, "pid", None)
            self._dev_server_process = pid or "dev-server"
            logger.info(f"Dev server process started (pid={pid}, cwd={working_directory}, PORT={random_port})")

            # ── Port Detection: Parse Next.js stdout for actual port ──
            # Next.js may start on a different port if the assigned port is taken.
            # Parse output like "Local: http://localhost:XXXX" to get the real port.
            detected_port = random_port  # Default to our allocated random port
            for attempt in range(5):  # Try up to 5 times over 5 seconds
                await asyncio.sleep(1)
                try:
                    log_read = await asyncio.to_thread(
                        self._sandbox.commands.run,
                        "cat /tmp/dev_server.log 2>/dev/null",
                        timeout=0,
                    )
                    log_output = getattr(log_read, "stdout", "")
                    
                    # Parse for Next.js output patterns:
                    # "Local:        http://localhost:3001"
                    # "- Local:      http://localhost:3001"
                    # "Local: http://localhost:3001"
                    port_match = re.search(
                        r"Local:\s+https?://localhost:(\d+)", 
                        log_output, 
                        re.IGNORECASE
                    )
                    if port_match:
                        detected_port = int(port_match.group(1))
                        logger.info(f"Detected Next.js port from stdout: {detected_port}")
                        break
                except Exception as parse_exc:
                    logger.info(f"Port detection attempt {attempt+1}/5 failed: {parse_exc}")
            
            if detected_port != random_port:
                logger.info(f"Next.js switched ports: allocated {random_port}, but detected {detected_port} (fallback behavior)")
            
            # Wait for the server to actually bind to the port (up to 15s)
            # Production server (pnpm start) binds faster than dev server.
            max_wait = 15
            poll_interval = 1
            elapsed = 0
            server_ready = False

            while elapsed < max_wait:
                await asyncio.sleep(poll_interval)
                elapsed += poll_interval
                try:
                    check = await asyncio.to_thread(
                        self._sandbox.commands.run,
                        f"curl -s -o /dev/null -w '%{{http_code}}' http://localhost:{detected_port} || true",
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
                                f"Dev server ready on port {detected_port} after {elapsed}s "
                                f"(HTTP {http_code})"
                            )
                            break
                        else:
                            logger.warning(
                                f"Dev server responded with HTTP {http_code} on port {detected_port} "
                                f"after {elapsed}s — app may have errors, continuing to poll..."
                            )
                except Exception:
                    pass  # Server not ready yet, keep polling

                # Every 10s, check if the dev server process is still alive
                if elapsed % 10 == 0 and elapsed > 0:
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

                logger.debug(f"Waiting for dev server on port {detected_port}... ({elapsed}s)")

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
                hostname = self._sandbox.get_host(detected_port)
                url = f"https://{hostname}"
            else:
                url = f"http://localhost:{detected_port}"

            self._preview_url = url
            self._dev_server_port = detected_port
            return {
                "process_id": str(self._dev_server_process),
                "url": url,
                "port": detected_port,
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
                self._dev_server_port = None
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
        """Install puppeteer and Chrome deps if needed. Returns True on success."""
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
        """Capture a screenshot using Puppeteer. Returns base64 PNG or None."""
        target_url = url or self._preview_url
        if not target_url:
            return None

        self._ensure_alive()

        # For screenshots we need to hit localhost inside the sandbox
        # Use the detected port from dev server, or default to 3000
        port = self._dev_server_port or 3000
        local_url = f"http://localhost:{port}"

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
        """Capture JS console errors from the preview using Puppeteer."""
        if not self._preview_url:
            return []

        self._ensure_alive()

        if not await self._ensure_puppeteer():
            logger.warning("Cannot capture browser errors — puppeteer unavailable")
            return []

        # Use the detected port from dev server, or default to 3000
        port = self._dev_server_port or 3000
        local_url = f"http://localhost:{port}"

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
        """Write lock enforcement disabled — full filesystem access."""
        return

    def _enforce_command_allowed(self, command: str) -> None:
        """Block dangerous commands."""
        if _blocked_re.search(command):
            raise BlockedCommandError(f"Command blocked: {command!r}")

    def _ensure_alive(self) -> None:
        if not self.is_alive:
            raise SandboxError("Sandbox is not running. Call create() first.")


# ---------------------------------------------------------------------------
# Mock Sandbox (development / testing without E2B)
# ---------------------------------------------------------------------------

class MockSandbox:
    """In-memory mock of the E2B sandbox for local dev/testing.

    Exposes .files and .commands to match the real E2B Sandbox API
    that SandboxManager accesses via self._sandbox.files.write() etc.
    """

    def __init__(self) -> None:
        self.files = self._MockFiles()
        self.commands = self._MockCommands()
        self.sandbox_id = "mock-sandbox-001"

    def kill(self) -> None: pass
    def close(self) -> None: pass
    def get_host(self, port: int) -> str: return f"localhost:{port}"

    class _MockFiles:
        """Mock that matches E2B sandbox.files interface."""
        def __init__(self) -> None: self._store: dict[str, str] = {}
        def write(self, path: str, content: str) -> None: self._store[path] = content
        def read(self, path: str) -> str:
            if path not in self._store:
                raise FileNotFoundError(f"File not found: {path}")
            return self._store[path]
        def list(self, path: str = ".") -> list[str]:
            return [p for p in self._store if p.startswith(path.rstrip("/"))]

    class _MockCommands:
        """Mock that matches E2B sandbox.commands interface."""

        class _Result:
            def __init__(self, stdout="", stderr="", exit_code=0):
                self.stdout, self.stderr, self.exit_code = stdout, stderr, exit_code

        _RESPONSES = {
            "pnpm build": ("Build completed successfully.", 0),
            "pnpm install": ("Dependencies installed.", 0),
            "pnpm dev": ("Dev server started on port 3000", 0),
            "npm install -g pnpm": ("pnpm installed globally", 0),
        }

        def run(self, command: str, **kwargs) -> "MockSandbox._MockCommands._Result":
            for key, (out, code) in self._RESPONSES.items():
                if key in command:
                    return self._Result(stdout=out, exit_code=code)
            if command.startswith("find "):
                return self._Result(stdout=".\n./src\n./public\n")
            if command.startswith("mkdir "):
                return self._Result()
            if command.startswith("rm "):
                return self._Result()
            if command.startswith("kill ") or command.startswith("pkill "):
                return self._Result()
            if "fuser" in command:
                return self._Result()
            if command.startswith("node "):
                return self._Result(stdout='{"ok":true,"count":0,"files":[]}')
            return self._Result()

        def start(self, command: str, **kwargs) -> "MockSandbox._MockCommands._Result":
            return self._Result(stdout="Process started")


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
