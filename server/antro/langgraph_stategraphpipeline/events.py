"""TODO 1.10 — Event Emitter.

Publishes SSE events via Redis Pub/Sub. Called inside node functions
before/after agent execution and at HITL checkpoints.

The SSE stream endpoint (Phase 5) subscribes to these channels and
forwards events to the frontend.

Channel pattern: ``sse:{build_id}``
Replay buffer: Last 100 events stored in ``sse:{build_id}:history`` (Redis list)
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from savannah.models.events import (
    AgentCompletedEvent,
    AgentFailedEvent,
    AgentProgressEvent,
    AgentStartedEvent,
    BuildCompletedEvent,
    BuildFailedEvent,
    EventType,
    PipelinePausedEvent,
    PipelineResumedEvent,
    SSEEvent,
    UpdateCompletedEvent,
)

if TYPE_CHECKING:
    import redis.asyncio as aioredis

logger = logging.getLogger("savannah.orchestrator.events")

# Max events kept in replay buffer per build
_REPLAY_BUFFER_SIZE = 100
_REPLAY_TTL_SECONDS = 7 * 24 * 3600  # 7 days


class EventEmitter:
    """Publishes SSE events to Redis Pub/Sub + replay buffer.

    Injected into node functions. In test mode, can operate without
    Redis by collecting events in-memory.

    Usage::

        emitter = EventEmitter(redis_client)
        await emitter.agent_started(build_id, "architecture", phase="generating")
        # ... agent runs ...
        await emitter.agent_completed(build_id, "architecture", duration_ms=1200)
    """

    def __init__(self, redis_client: aioredis.Redis | None = None):
        self._redis = redis_client
        self._local_buffer: list[SSEEvent] = []  # For testing without Redis

    # ------------------------------------------------------------------
    # Core publish
    # ------------------------------------------------------------------

    async def emit(self, event: SSEEvent) -> None:
        """Publish an SSE event to Redis Pub/Sub and replay buffer."""
        channel = f"sse:{event.build_id}"
        payload = event.model_dump_json()

        if self._redis is not None:
            try:
                # Publish to Pub/Sub for live subscribers
                await self._redis.publish(channel, payload)

                # Append to replay buffer for reconnections
                history_key = f"{channel}:history"
                await self._redis.rpush(history_key, payload)
                await self._redis.ltrim(history_key, -_REPLAY_BUFFER_SIZE, -1)
                await self._redis.expire(history_key, _REPLAY_TTL_SECONDS)
            except Exception:
                logger.exception("EventEmitter: failed to publish to Redis")
        else:
            # Test mode — collect in memory
            self._local_buffer.append(event)

        logger.debug("Event: %s/%s", event.event_type, event.build_id)

    # ------------------------------------------------------------------
    # Convenience methods for node functions
    # ------------------------------------------------------------------

    async def agent_started(self, build_id: str, agent_name: str, phase: str = "") -> None:
        await self.emit(AgentStartedEvent(build_id=build_id, agent_name=agent_name, phase=phase))

    async def agent_progress(
        self,
        build_id: str,
        agent_name: str,
        message: str = "",
        iteration: int = 1,
        max_iterations: int = 2,
    ) -> None:
        await self.emit(
            AgentProgressEvent(
                build_id=build_id,
                agent_name=agent_name,
                message=message,
                iteration=iteration,
                max_iterations=max_iterations,
            )
        )

    async def agent_completed(
        self,
        build_id: str,
        agent_name: str,
        duration_ms: int = 0,
        status: str = "success",
        summary: str = "",
    ) -> None:
        await self.emit(
            AgentCompletedEvent(
                build_id=build_id,
                agent_name=agent_name,
                duration_ms=duration_ms,
                status=status,
                summary=summary,
            )
        )

    async def agent_failed(
        self,
        build_id: str,
        agent_name: str,
        error_code: str = "",
        error_message: str = "",
        recovery_action: str = "",
    ) -> None:
        await self.emit(
            AgentFailedEvent(
                build_id=build_id,
                agent_name=agent_name,
                error_code=error_code,
                error_message=error_message,
                recovery_action=recovery_action,
            )
        )

    async def pipeline_paused(
        self,
        build_id: str,
        checkpoint: str,
        approval_request: dict[str, Any] | None = None,
    ) -> None:
        await self.emit(
            PipelinePausedEvent(
                build_id=build_id,
                checkpoint=checkpoint,
                approval_request=approval_request or {},
            )
        )

    async def pipeline_resumed(
        self,
        build_id: str,
        checkpoint: str,
        action: str,
        feedback_round: int = 0,
    ) -> None:
        await self.emit(
            PipelineResumedEvent(
                build_id=build_id,
                checkpoint=checkpoint,
                action=action,
                feedback_round=feedback_round,
            )
        )

    async def build_completed(
        self,
        build_id: str,
        live_url: str = "",
        deployment_id: str = "",
        total_duration_ms: int = 0,
        total_cost_usd: float = 0.0,
        screenshot_url: str = "",
    ) -> None:
        await self.emit(
            BuildCompletedEvent(
                build_id=build_id,
                live_url=live_url,
                deployment_id=deployment_id,
                total_duration_ms=total_duration_ms,
                total_cost_usd=total_cost_usd,
                screenshot_url=screenshot_url,
            )
        )

    async def build_failed(
        self,
        build_id: str,
        error_code: str = "",
        error_message: str = "",
        failed_agent: str = "",
    ) -> None:
        await self.emit(
            BuildFailedEvent(
                build_id=build_id,
                error_code=error_code,
                error_message=error_message,
                failed_agent=failed_agent,
            )
        )

    async def update_completed(
        self,
        build_id: str,
        live_url: str = "",
        changes_applied: list[str] | None = None,
        agents_executed: list[str] | None = None,
        total_duration_ms: int = 0,
    ) -> None:
        await self.emit(
            UpdateCompletedEvent(
                build_id=build_id,
                live_url=live_url,
                changes_applied=changes_applied or [],
                agents_executed=agents_executed or [],
                total_duration_ms=total_duration_ms,
            )
        )

    # ------------------------------------------------------------------
    # Replay buffer access (for SSE endpoint reconnections)
    # ------------------------------------------------------------------

    async def get_replay_events(self, build_id: str, after_index: int = 0) -> list[str]:
        """Get events from replay buffer for reconnection.

        Returns raw JSON strings suitable for direct SSE streaming.
        """
        if self._redis is None:
            return [e.model_dump_json() for e in self._local_buffer[after_index:]]

        history_key = f"sse:{build_id}:history"
        return await self._redis.lrange(history_key, after_index, -1)

    # ------------------------------------------------------------------
    # Test helpers
    # ------------------------------------------------------------------

    def get_local_events(self) -> list[SSEEvent]:
        """Get locally buffered events (test mode only)."""
        return list(self._local_buffer)

    def clear_local_events(self) -> None:
        """Clear local event buffer (test mode only)."""
        self._local_buffer.clear()
