"""
Frontend Agent — SSE Event Emitters
====================================

Frontend-specific event payloads emitted through the orchestrator's
existing SSEEmitter AND Redis pub/sub for FE hydration.

Dual-write strategy:
- In-memory SSEEmitter: For orchestrator-internal subscribers (asyncio queues)
- Redis Stream + Pub/Sub: For frontend clients via stream_from_redis() SSE endpoint

All events use EventType.AGENT_PROGRESS with typed data payloads for
the "Polaroid UX" — showing the site being built element by element.

16 event sub-types:
- frontend_started
- thinking
- tool_call
- file_created / file_updated
- install_started / install_complete
- build_started / build_result
- repair_attempt
- model_escalated
- preview_ready
- screenshot_captured
- frontend_complete / frontend_failed
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from app.orchestrator.events.models import AgentEvent, EventType

if TYPE_CHECKING:
    from app.core.redis_handlers import PubSubHandler, StreamHandler

logger = logging.getLogger(__name__)

AGENT_NAME = "frontend_agent"

# Redis stream max length per session
_REDIS_STREAM_MAXLEN = 5000


class FrontendEventEmitter:
    """
    Wrapper around the orchestrator SSEEmitter that provides
    convenience methods for all 16 frontend-specific event types.

    Dual-write: every event goes to both:
    1. In-memory SSEEmitter (orchestrator internal fan-out)
    2. Redis Stream + Pub/Sub (frontend client hydration via SSE)

    Redis is optional — if redis_publisher is not provided, events
    only go to the in-memory emitter (backwards-compatible).
    """

    def __init__(
        self,
        emitter,
        session_id: str,
        *,
        redis_publisher: "PubSubHandler | None" = None,
        redis_stream: "StreamHandler | None" = None,
        project_uid: str = "",
    ) -> None:
        """
        Args:
            emitter: The SSEEmitter instance from context['emitter'].
            session_id: The orchestrator session ID.
            redis_publisher: PubSubHandler for Redis Pub/Sub + Stream dual-write.
            redis_stream: StreamHandler for Redis Stream persistence.
            project_uid: Project UID used as Redis channel key
                         (channel: events:generation_{project_uid}).
        """
        self._emitter = emitter
        self._session_id = session_id
        self._redis_publisher = redis_publisher
        self._redis_stream = redis_stream
        self._project_uid = project_uid
        self._redis_session_id = f"generation_{project_uid}" if project_uid else ""
        self._start_time = time.time()

    async def _emit(self, frontend_event: str, data: Dict[str, Any]) -> None:
        """
        Emit a frontend-specific progress event.

        Dual-writes to:
        1. In-memory SSEEmitter (always)
        2. Redis Stream + Pub/Sub (if redis_publisher is available)
        """
        payload = {
            "frontend_event": frontend_event,
            "agent_name": AGENT_NAME,
            "elapsed_ms": int((time.time() - self._start_time) * 1000),
            **data,
        }

        # 1. In-memory SSEEmitter (orchestrator internal)
        await self._emitter.emit(AgentEvent(
            event_type=EventType.AGENT_PROGRESS,
            session_id=self._session_id,
            agent_name=AGENT_NAME,
            data=payload,
        ))

        # 2. Redis Stream + Pub/Sub (frontend client hydration)
        if self._redis_publisher and self._redis_stream and self._redis_session_id:
            try:
                await self._redis_publisher.publish_to_stream_and_pubsub(
                    session_id=self._redis_session_id,
                    event_type=f"agent_progress.{frontend_event}",
                    event_data=payload,
                    stream_handler=self._redis_stream,
                    maxlen=_REDIS_STREAM_MAXLEN,
                )
            except Exception as exc:
                # Redis failure must never crash the agent — log and continue
                logger.warning(
                    f"Redis publish failed for {frontend_event}: {exc}"
                )

    # ------------------------------------------------------------------
    # Lifecycle Events
    # ------------------------------------------------------------------

    async def frontend_started(
        self,
        business_type: str = "",
        complexity: str = "standard",
        file_count: int = 0,
    ) -> None:
        """Emitted when the frontend agent begins execution."""
        await self._emit("frontend_started", {
            "business_type": business_type,
            "complexity": complexity,
            "file_count": file_count,
        })

    async def frontend_complete(
        self,
        files_created: List[str],
        build_success: bool,
        duration_ms: int,
    ) -> None:
        """Emitted when the frontend agent finishes successfully."""
        await self._emit("frontend_complete", {
            "files_created": files_created,
            "file_count": len(files_created),
            "build_success": build_success,
            "duration_ms": duration_ms,
        })

    async def frontend_failed(
        self,
        error: str,
        iterations_used: int,
        handoff_to: str = "repair_agent",
    ) -> None:
        """Emitted when the frontend agent fails and hands off."""
        await self._emit("frontend_failed", {
            "error": error,
            "iterations_used": iterations_used,
            "handoff_to": handoff_to,
        })

    # ------------------------------------------------------------------
    # Thinking / Tool Events
    # ------------------------------------------------------------------

    async def thinking(self, thought_summary: str) -> None:
        """Emitted when the agent is reasoning (optional, debug mode)."""
        await self._emit("thinking", {
            "thought_summary": thought_summary[:500],
        })

    async def thought(self, content: str, is_done: bool = False) -> None:
        """Emitted with the agent's implementation plan (<savthought>). Streamed incrementally."""
        await self._emit("thought", {
            "message_id": f"fe_{self._session_id}",
            "content": content,
            "is_done": is_done,
        })

    async def reasoning(self, content: str, is_done: bool = False) -> None:
        """Emitted with the agent's design reasoning (<savreasoning>). Streamed incrementally."""
        await self._emit("reasoning", {
            "message_id": f"fe_{self._session_id}",
            "content": content,
            "is_done": is_done,
        })

    async def suggestions(self, content: str, is_done: bool = False) -> None:
        """Emitted with improvement suggestions (<savsuggestions>). Streamed incrementally."""
        await self._emit("suggestions", {
            "message_id": f"fe_{self._session_id}",
            "content": content,
            "is_done": is_done,
        })

    async def tool_call(self, tool: str, args: Dict[str, Any]) -> None:
        """Emitted when the agent invokes a tool."""
        # Sanitize args — don't send full file contents over SSE
        sanitized_args = {}
        for k, v in args.items():
            if k == "content" and isinstance(v, str) and len(v) > 100:
                sanitized_args[k] = f"({len(v)} chars)"
            else:
                sanitized_args[k] = v
        await self._emit("tool_call", {
            "tool": tool,
            "args": sanitized_args,
        })

    # ------------------------------------------------------------------
    # File Events
    # ------------------------------------------------------------------

    async def file_created(
        self,
        path: str,
        size_bytes: int = 0,
        purpose: str = "",
    ) -> None:
        """Emitted when a file is created in the sandbox."""
        await self._emit("file_created", {
            "path": path,
            "size_bytes": size_bytes,
            "purpose": purpose,
        })

    async def file_updated(self, path: str, change_summary: str = "") -> None:
        """Emitted when a file is modified."""
        await self._emit("file_updated", {
            "path": path,
            "change_summary": change_summary,
        })

    # ------------------------------------------------------------------
    # Install / Build Events
    # ------------------------------------------------------------------

    async def install_started(self, package_count: int = 0) -> None:
        """Emitted when pnpm install begins."""
        await self._emit("install_started", {
            "package_count": package_count,
        })

    async def install_complete(self, duration_ms: int, package_count: int = 0) -> None:
        """Emitted when pnpm install finishes."""
        await self._emit("install_complete", {
            "duration_ms": duration_ms,
            "package_count": package_count,
        })

    async def build_started(self) -> None:
        """Emitted when pnpm build begins."""
        await self._emit("build_started", {})

    async def build_result(
        self,
        success: bool,
        error_summary: Optional[str] = None,
        duration_ms: int = 0,
    ) -> None:
        """Emitted when pnpm build finishes."""
        await self._emit("build_result", {
            "success": success,
            "error_summary": error_summary,
            "duration_ms": duration_ms,
        })

    # ------------------------------------------------------------------
    # Repair / Escalation Events
    # ------------------------------------------------------------------

    async def repair_attempt(self, file: str, error_type: str) -> None:
        """Emitted when the agent attempts to fix a build error."""
        await self._emit("repair_attempt", {
            "file": file,
            "error_type": error_type,
        })

    async def model_escalated(self, from_model: str, to_model: str) -> None:
        """Emitted when escalating from Sonnet to Opus."""
        await self._emit("model_escalated", {
            "from_model": from_model,
            "to_model": to_model,
        })

    # ------------------------------------------------------------------
    # Preview Events
    # ------------------------------------------------------------------

    async def preview_ready(self, url: str) -> None:
        """Emitted when the preview URL is available."""
        await self._emit("preview_ready", {
            "url": url,
        })

    async def screenshot_captured(self, image_base64: str) -> None:
        """Emitted when a screenshot is captured."""
        await self._emit("screenshot_captured", {
            "image_base64": image_base64[:100] + "..." if len(image_base64) > 100 else image_base64,
            "has_image": True,
        })
