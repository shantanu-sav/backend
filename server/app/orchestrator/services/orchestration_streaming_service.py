"""
Orchestration SSE Streaming Service
====================================

Two-phase SSE streaming for orchestrator pipeline events.

Architecture:
    Phase A (Replay):  Read missed events from Redis Stream (``XRANGE`` / ``XREAD``)
    Phase B (Live):    Subscribe to Redis Pub/Sub channel for real-time events

Key pattern:
    - Stream key / Channel: ``events:orchestration_{session_id}``
    - Events are written by ``SSEEmitter.emit()`` (runs in Celery worker)
    - Events are read here (runs in FastAPI API process)

Mirrors ``StreamingService.stream_from_redis()`` from generation streaming.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncGenerator, Optional, Set

from app.core.redis_client import redis_client, get_redis
from app.core.redis_handlers import StreamHandler, HeartbeatHandler

logger = logging.getLogger(__name__)

# Stream key prefix — must match the one used by SSEEmitter
_STREAM_PREFIX = "orchestration"

# Heartbeat interval for SSE keep-alive (seconds)
_HEARTBEAT_INTERVAL = 15

# Terminal event types — close the SSE stream when seen
TERMINAL_EVENTS: Set[str] = {
    "pipeline_completed",
    "pipeline_failed",
    "pipeline_cancelled",
}


class OrchestrationStreamingService:
    """
    Stateless service that streams orchestration events to a client via SSE.

    Usage (in the FastAPI endpoint)::

        return StreamingResponse(
            OrchestrationStreamingService.stream_events(
                session_id="orch_abc123",
                user_id=42,
                last_event_id=None,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", ...},
        )
    """

    @staticmethod
    async def stream_events(
        session_id: str,
        user_id: int,
        last_event_id: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Async generator that yields SSE text frames for an orchestration session.

        Args:
            session_id: Orchestrator session ID (e.g. ``orch_abc123``).
            user_id:    Authenticated user — must match session owner.
            last_event_id: Redis Stream ID to resume from (optional).
                           Pass ``None`` or ``"0"`` to stream from the beginning.

        Yields:
            SSE-formatted text frames (``id: …\\nevent: …\\ndata: …\\n\\n``).
        """
        from app.orchestrator.engine.session_manager import OrchestratorSessionManager

        redis = await get_redis()
        heartbeat = HeartbeatHandler(interval=_HEARTBEAT_INTERVAL)

        try:
            # ── 1. Auth — verify session belongs to user ──────────────
            session = await OrchestratorSessionManager.get_session(session_id)
            if not session:
                error = json.dumps({"message": "Session not found"})
                yield f"event: error\ndata: {error}\n\n"
                return

            session_user_id = str(session.get("user_id", ""))
            if session_user_id != str(user_id):
                error = json.dumps({"message": "Unauthorized"})
                yield f"event: error\ndata: {error}\n\n"
                return

            # ── 2. ACK with session metadata ──────────────────────────
            agent_names_raw = session.get("agent_names", "[]")
            try:
                agent_names = json.loads(agent_names_raw)
            except (json.JSONDecodeError, TypeError):
                agent_names = []

            ack_payload = json.dumps({
                "message": "Stream connected",
                "session_id": session_id,
                "pipeline_name": session.get("pipeline_name", ""),
                "agents": agent_names,
                "total_agents": len(agent_names),
            })
            yield f"event: connected\ndata: {ack_payload}\n\n"

            stream_session_id = f"{_STREAM_PREFIX}_{session_id}"
            stream_handler = StreamHandler(redis_client)
            channel = f"events:{stream_session_id}"

            # ── 3. Subscribe to Pub/Sub BEFORE replay ─────────────────
            # This prevents the race condition where events emitted between
            # replay-end and subscribe-start would be lost.
            pubsub = redis.pubsub()
            await pubsub.subscribe(channel)
            logger.info(f"SSE: subscribed to {channel} (pre-replay)")

            try:
                # ── 4. Phase A: Replay missed events from Stream ──────
                last_replayed_id: Optional[str] = None
                if last_event_id:
                    logger.info(
                        f"SSE Replay: session={session_id} from={last_event_id}"
                    )
                    events = await stream_handler.read_events(
                        session_id=stream_session_id,
                        last_event_id=last_event_id,
                        count=1000,
                    )
                    for event_id, event_data in events:
                        event_type = event_data.get("type", "unknown")
                        payload = event_data.get("data", {})
                        if isinstance(payload, str):
                            try:
                                payload = json.loads(payload)
                            except (json.JSONDecodeError, TypeError):
                                pass

                        yield (
                            f"id: {event_id}\n"
                            f"event: {event_type}\n"
                            f"data: {json.dumps(payload)}\n\n"
                        )
                        last_replayed_id = event_id

                        if event_type in TERMINAL_EVENTS:
                            logger.info(
                                f"SSE Replay: terminal event '{event_type}' for "
                                f"session={session_id} — closing"
                            )
                            return

                    logger.info(
                        f"SSE Replay: replayed {len(events)} events for "
                        f"session={session_id}"
                    )

                # ── 5. Phase B: Live Pub/Sub ──────────────────────────
                # Drain any pub/sub messages that arrived during replay,
                # dedup against already-replayed stream IDs.
                while True:
                    # Heartbeat keep-alive
                    if heartbeat.should_send_heartbeat():
                        yield heartbeat.get_heartbeat_sse()

                    # Non-blocking message check with short timeout
                    try:
                        message = await asyncio.wait_for(
                            pubsub.get_message(ignore_subscribe_messages=True),
                            timeout=0.5,
                        )
                    except asyncio.TimeoutError:
                        continue

                    if message and message["type"] == "message":
                        try:
                            event = json.loads(message["data"])
                        except (json.JSONDecodeError, TypeError):
                            logger.warning(
                                f"SSE Live: bad message on {channel}"
                            )
                            continue

                        event_id = event.get("id", "0-0")
                        event_type = event.get("type", "unknown")
                        payload = event.get("data", {})

                        # Dedup: skip events already sent during replay
                        if last_replayed_id and event_id <= last_replayed_id:
                            continue

                        yield (
                            f"id: {event_id}\n"
                            f"event: {event_type}\n"
                            f"data: {json.dumps(payload)}\n\n"
                        )

                        if event_type in TERMINAL_EVENTS:
                            logger.info(
                                f"SSE Live: terminal event '{event_type}' for "
                                f"session={session_id} — closing"
                            )
                            break

                    # Extra heartbeat check after processing
                    if heartbeat.should_send_heartbeat():
                        yield heartbeat.get_heartbeat_sse()

            finally:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
                logger.info(
                    f"SSE Live: unsubscribed from {channel}"
                )

        except asyncio.CancelledError:
            logger.info(f"SSE stream cancelled for session={session_id}")
        except Exception as e:
            logger.exception(
                f"SSE stream error for session={session_id}: {e}"
            )
            error_data = json.dumps({
                "message": f"Streaming error: {str(e)}",
                "error": True,
            })
            yield f"event: error\ndata: {error_data}\n\n"
