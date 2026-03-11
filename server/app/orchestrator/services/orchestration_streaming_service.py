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
import time
from typing import AsyncGenerator, Optional, Set

from redis.exceptions import ConnectionError as RedisConnectionError, RedisError

from app.core.redis_client import redis_client, get_redis
from app.core.redis_handlers import StreamHandler, HeartbeatHandler
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# Stream key prefix — must match the one used by SSEEmitter
_STREAM_PREFIX = "orchestration"

# Heartbeat interval for SSE keep-alive (seconds)
_HEARTBEAT_INTERVAL = 15

# Terminal event types — close the SSE stream when seen (both replay & live).
TERMINAL_EVENTS: Set[str] = {
    "pipeline_completed",
    "pipeline_failed",
    "pipeline_cancelled",
}

# Events that are terminal only during the LIVE phase (not during replay).
# approval_request closes the live stream so the client can render the
# HITL dialog and POST /run?interrupt_id=...&resume_value=... later.
# During replay on resume, these are delivered without closing.
_LIVE_ONLY_TERMINAL: Set[str] = {
    "approval_request",
    "pipeline_paused",
}

# Maximum time (seconds) to wait without receiving any event before
# assuming the pipeline has silently died and closing the stream.
_STALE_SESSION_TIMEOUT = 600  # 10 minutes

# Max retries for transient Redis failures during replay / live phases.
_MAX_REDIS_RETRIES = 3
_REDIS_RETRY_DELAY = 2  # seconds between retries


def _sse_error(message: str, code: str = "STREAM_ERROR") -> str:
    """Build a formatted SSE error frame."""
    payload = json.dumps({"message": message, "error": True, "code": code})
    return f"event: error\ndata: {payload}\n\n"


def _parse_stream_id(stream_id: str) -> tuple[int, int]:
    """Parse a Redis Stream ID (e.g. ``"1700000000000-1"``) into an ``(ms, seq)`` tuple.

    This enables correct **numeric** comparison instead of lexicographic string
    comparison (where ``"9-0" > "10-0"`` would be wrong).
    """
    try:
        ms_str, seq_str = stream_id.split("-", 1)
        return (int(ms_str), int(seq_str))
    except (ValueError, AttributeError):
        return (0, 0)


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
        is_resume: bool = False,
    ) -> AsyncGenerator[str, None]:
        """
        Async generator that yields SSE text frames for an orchestration session.

        Args:
            session_id: Orchestrator session ID (e.g. ``orch_abc123``).
            user_id:    Authenticated user — must match session owner.
            last_event_id: Redis Stream ID to resume from (optional).
                           Pass ``None`` or ``"0"`` to stream from the beginning.
            is_resume: When True (HITL resume), old terminal events and
                       approval_request in the replay phase are delivered
                       but do NOT close the stream.  Only fresh terminal
                       events received during the live phase will close it.

        Yields:
            SSE-formatted text frames (``id: …\\nevent: …\\ndata: …\\n\\n``).
        """
        from app.orchestrator.engine.session_manager import OrchestratorSessionManager

        pubsub = None  # track for cleanup in all code paths

        # ── 0. Redis connection ───────────────────────────────────────
        try:
            redis = await get_redis()
        except (RedisConnectionError, RedisError, OSError) as exc:
            logger.error(f"SSE: Redis unavailable for session={session_id}: {exc}")
            yield _sse_error("Service temporarily unavailable — Redis connection failed", "REDIS_UNAVAILABLE")
            return
        except Exception as exc:
            logger.exception(f"SSE: unexpected error getting Redis for session={session_id}: {exc}")
            yield _sse_error("Internal server error", "INTERNAL_ERROR")
            return

        heartbeat = HeartbeatHandler(interval=_HEARTBEAT_INTERVAL)

        try:
            # ── 1. Auth — verify session belongs to user ──────────────
            try:
                session = await OrchestratorSessionManager.get_session(session_id)
            except (RedisConnectionError, RedisError) as exc:
                logger.error(f"SSE: Redis error fetching session {session_id}: {exc}")
                yield _sse_error("Failed to fetch session — Redis error", "REDIS_ERROR")
                return
            except Exception as exc:
                logger.exception(f"SSE: unexpected error fetching session {session_id}: {exc}")
                yield _sse_error("Failed to fetch session", "INTERNAL_ERROR")
                return

            if not session:
                yield _sse_error("Session not found", "SESSION_NOT_FOUND")
                return

            session_user_id = str(session.get("user_id", ""))
            if session_user_id != str(user_id):
                yield _sse_error("Unauthorized — session belongs to another user", "UNAUTHORIZED")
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
            try:
                pubsub = redis.pubsub()
                await pubsub.subscribe(channel)
                logger.info(f"SSE: subscribed to {channel} (pre-replay)")
            except (RedisConnectionError, RedisError) as exc:
                logger.error(f"SSE: Pub/Sub subscribe failed for {channel}: {exc}")
                yield _sse_error("Failed to subscribe to event channel", "PUBSUB_ERROR")
                return
            except Exception as exc:
                logger.exception(f"SSE: unexpected Pub/Sub error for {channel}: {exc}")
                yield _sse_error("Failed to subscribe to event channel", "INTERNAL_ERROR")
                return

            try:
                # ── 4. Phase A: Replay missed events from Stream ──────
                last_replayed_id: Optional[str] = None
                if last_event_id:
                    logger.info(
                        f"SSE Replay: session={session_id} from={last_event_id}"
                    )

                    events = []
                    for attempt in range(1, _MAX_REDIS_RETRIES + 1):
                        try:
                            events = await stream_handler.read_events(
                                session_id=stream_session_id,
                                last_event_id=last_event_id,
                                count=1000,
                            )
                            break  # success
                        except (RedisConnectionError, RedisError) as exc:
                            logger.warning(
                                f"SSE Replay: Redis read failed (attempt {attempt}/{_MAX_REDIS_RETRIES}) "
                                f"for session={session_id}: {exc}"
                            )
                            if attempt == _MAX_REDIS_RETRIES:
                                yield _sse_error(
                                    "Failed to replay events — Redis unavailable after retries",
                                    "REPLAY_FAILED",
                                )
                                return
                            await asyncio.sleep(_REDIS_RETRY_DELAY)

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
                            if is_resume:
                                # During HITL resume, old terminal events
                                # (e.g. pipeline_failed from a prior attempt)
                                # are delivered but do NOT close the stream.
                                logger.info(
                                    f"SSE Replay: skipping terminal close for "
                                    f"'{event_type}' (is_resume=True) "
                                    f"session={session_id}"
                                )
                            else:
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
                last_event_time = time.monotonic()
                consecutive_redis_errors = 0

                while True:
                    # ── Stale session guard ────────────────────────────
                    # If no event arrives for _STALE_SESSION_TIMEOUT seconds,
                    # the pipeline likely crashed without emitting a terminal event.
                    elapsed_since_last = time.monotonic() - last_event_time
                    if elapsed_since_last > _STALE_SESSION_TIMEOUT:
                        logger.warning(
                            f"SSE Live: no events for {_STALE_SESSION_TIMEOUT}s — "
                            f"closing stale stream for session={session_id}"
                        )
                        yield _sse_error(
                            f"No events received for {_STALE_SESSION_TIMEOUT}s — stream closed",
                            "STALE_SESSION",
                        )
                        break

                    # Heartbeat keep-alive
                    if heartbeat.should_send_heartbeat():
                        yield heartbeat.get_heartbeat_sse()

                    # Non-blocking message check with short timeout
                    try:
                        message = await asyncio.wait_for(
                            pubsub.get_message(ignore_subscribe_messages=True),
                            timeout=0.5,
                        )
                        # Reset error counter on successful Redis call
                        consecutive_redis_errors = 0
                    except asyncio.TimeoutError:
                        continue
                    except (RedisConnectionError, RedisError, OSError) as exc:
                        consecutive_redis_errors += 1
                        logger.warning(
                            f"SSE Live: Pub/Sub read error #{consecutive_redis_errors} "
                            f"for session={session_id}: {exc}"
                        )
                        if consecutive_redis_errors >= _MAX_REDIS_RETRIES:
                            logger.error(
                                f"SSE Live: Redis failed {_MAX_REDIS_RETRIES} times — "
                                f"closing stream for session={session_id}"
                            )
                            yield _sse_error(
                                "Lost connection to event stream — please reconnect",
                                "REDIS_DISCONNECTED",
                            )
                            break
                        # Brief back-off before retrying
                        await asyncio.sleep(_REDIS_RETRY_DELAY)
                        continue

                    if message and message["type"] == "message":
                        raw_data = message.get("data")
                        if not raw_data:
                            continue

                        try:
                            event = json.loads(raw_data)
                        except (json.JSONDecodeError, TypeError):
                            logger.warning(
                                f"SSE Live: malformed JSON on {channel}: "
                                f"{raw_data[:200] if isinstance(raw_data, (str, bytes)) else type(raw_data)}"
                            )
                            continue

                        event_id = event.get("id", "0-0")
                        event_type = event.get("type", "unknown")
                        payload = event.get("data", {})

                        # Dedup: skip events already sent during replay
                        if last_replayed_id and _parse_stream_id(event_id) <= _parse_stream_id(last_replayed_id):
                            continue

                        last_event_time = time.monotonic()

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

                        if event_type in _LIVE_ONLY_TERMINAL:
                            if is_resume and event_type == "approval_request":
                                # During resume, LangGraph re-executes the node
                                # which re-emits approval_request before interrupt()
                                # returns the resume value.  Don't close — the
                                # approval_resolved and pipeline_resumed events
                                # follow immediately after.
                                logger.info(
                                    f"SSE Live: skipping approval_request close "
                                    f"(is_resume=True) session={session_id}"
                                )
                            else:
                                logger.info(
                                    f"SSE Live: terminal event '{event_type}' for "
                                    f"session={session_id} — closing"
                                )
                                break

                    # Extra heartbeat check after processing
                    if heartbeat.should_send_heartbeat():
                        yield heartbeat.get_heartbeat_sse()

            finally:
                # ── Pub/Sub cleanup (always runs) ─────────────────────
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.close()
                    logger.info(f"SSE: unsubscribed from {channel}")
                except Exception as cleanup_exc:
                    # Don't let cleanup errors propagate — just log
                    logger.warning(
                        f"SSE: cleanup error for {channel}: {cleanup_exc}"
                    )

        except asyncio.CancelledError:
            logger.info(f"SSE: client disconnected for session={session_id}")
        except GeneratorExit:
            logger.info(f"SSE: generator closed for session={session_id}")
        except (RedisConnectionError, RedisError) as exc:
            logger.error(f"SSE: Redis error for session={session_id}: {exc}")
            yield _sse_error("Redis connection lost", "REDIS_ERROR")
        except Exception as exc:
            logger.exception(f"SSE: unexpected error for session={session_id}: {exc}")
            yield _sse_error(f"Streaming error: {exc}", "INTERNAL_ERROR")
        finally:
            # ── Final safety net for Pub/Sub cleanup ──────────────────
            # Handles cases where error occurs before the inner try/finally.
            if pubsub is not None:
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.close()
                except Exception:
                    pass  # already cleaned up or already broken
