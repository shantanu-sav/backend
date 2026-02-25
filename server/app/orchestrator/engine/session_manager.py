"""
Orchestrator Session Manager
=============================

Manages the full lifecycle of an orchestrator pipeline session:
    create → track → update → finalize → cleanup

Sessions are stored in Redis (re-uses the project's existing RedisClient)
so they survive process restarts and can be queried from any worker.

The session_id is the single correlation key used across:
    - Agent logs
    - SSE events
    - API status polling
    - Pipeline results

This satisfies the acceptance criteria:
    "Session ID tracks the generation end-to-end"
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from app.core.redis_client import get_redis

from ..schemas import (
    AgentResult,
    AgentStateEnum,
    OrchestratorStatusResponse,
    PipelineResult,
    PipelineStateEnum,
)

logger = logging.getLogger(__name__)

# Redis key prefixes
_SESSION_PREFIX = "orch:session"
_SESSION_TTL = 7200  # 2 hours


class OrchestratorSessionManager:
    """
    CRUD + lifecycle operations for orchestrator sessions in Redis.

    Every pipeline run gets a unique session_id.  All state is persisted
    in a Redis hash so the SSE endpoint, status endpoint, and orchestrator
    engine can read/write independently.
    """

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    @staticmethod
    async def create_session(
        project_uid: str,
        user_id: int,
        pipeline_name: str,
        prompt: str,
        agent_names: List[str],
        metadata: Dict[str, Any] | None = None,
    ) -> str:
        """
        Create a new pipeline session in Redis.

        Returns:
            session_id (str): globally unique session identifier.
        """
        session_id = f"orch_{uuid.uuid4().hex[:16]}"
        redis = await get_redis()
        key = f"{_SESSION_PREFIX}:{session_id}"

        now = time.time()
        session_data = {
            "session_id": session_id,
            "project_uid": project_uid,
            "user_id": str(user_id),
            "pipeline_name": pipeline_name,
            "state": PipelineStateEnum.CREATED.value,
            "prompt": prompt,
            "agent_names": json.dumps(agent_names),
            "current_agent": "",
            "progress_pct": "0",
            "agent_results": json.dumps([]),
            "error": "",
            "started_at": str(now),
            "updated_at": str(now),
            "finished_at": "",
            "duration_ms": "",
            "metadata": json.dumps(metadata or {}),
            # Checkpoint and retry tracking
            "checkpoints": json.dumps({}),  # Dict[agent_name, checkpoint_data]
            "retry_counts": json.dumps({}),  # Dict[agent_name, int]
            "paused": "false",  # Human-in-the-loop pause flag
            "paused_at_agent": "",  # Which agent triggered pause
        }

        await redis.hset(key, mapping=session_data)
        await redis.expire(key, _SESSION_TTL)

        logger.info(
            f"Orchestrator session created: session_id={session_id} "
            f"project={project_uid} pipeline={pipeline_name} "
            f"agents={agent_names}"
        )
        return session_id

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    @staticmethod
    async def get_session(session_id: str) -> Optional[Dict[str, Any]]:
        """Return raw session dict from Redis, or None."""
        redis = await get_redis()
        key = f"{_SESSION_PREFIX}:{session_id}"
        data = await redis.hgetall(key)
        if not data:
            return None

        # Decode bytes if needed (redis-py returns str with decode_responses)
        decoded: Dict[str, Any] = {}
        for k, v in data.items():
            k_str = k.decode() if isinstance(k, bytes) else k
            v_str = v.decode() if isinstance(v, bytes) else v
            decoded[k_str] = v_str
        return decoded

    @staticmethod
    async def get_status(session_id: str) -> Optional[OrchestratorStatusResponse]:
        """Return a typed status response, or None if session doesn't exist."""
        raw = await OrchestratorSessionManager.get_session(session_id)
        if raw is None:
            return None

        agent_results_raw = json.loads(raw.get("agent_results", "[]"))
        agent_results = [AgentResult(**r) for r in agent_results_raw]

        return OrchestratorStatusResponse(
            session_id=raw["session_id"],
            project_uid=raw["project_uid"],
            pipeline_name=raw["pipeline_name"],
            state=PipelineStateEnum(raw["state"]),
            current_agent=raw.get("current_agent") or None,
            progress_pct=int(raw.get("progress_pct", 0)),
            agent_results=agent_results,
            error=raw.get("error") or None,
            started_at=float(raw["started_at"]) if raw.get("started_at") else None,
            duration_ms=float(raw["duration_ms"]) if raw.get("duration_ms") else None,
        )

    # ------------------------------------------------------------------
    # Update helpers
    # ------------------------------------------------------------------

    @staticmethod
    async def _update(session_id: str, fields: Dict[str, str]) -> None:
        """Low-level Redis hset with updated_at."""
        redis = await get_redis()
        key = f"{_SESSION_PREFIX}:{session_id}"
        fields["updated_at"] = str(time.time())
        await redis.hset(key, mapping=fields)

    async def set_running(self, session_id: str, agent_name: str) -> None:
        """Mark session as running, record which agent is active."""
        await self._update(session_id, {
            "state": PipelineStateEnum.RUNNING.value,
            "current_agent": agent_name,
        })

    async def update_progress(self, session_id: str, progress_pct: int, agent_name: str = "") -> None:
        fields: Dict[str, str] = {"progress_pct": str(progress_pct)}
        if agent_name:
            fields["current_agent"] = agent_name
        await self._update(session_id, fields)

    async def append_agent_result(self, session_id: str, result: AgentResult) -> None:
        """Append a completed agent result to the session."""
        raw = await self.get_session(session_id)
        if raw is None:
            logger.warning(f"Cannot append result; session {session_id} not found")
            return
        existing = json.loads(raw.get("agent_results", "[]"))
        existing.append(result.model_dump())
        await self._update(session_id, {
            "agent_results": json.dumps(existing),
        })

    # ------------------------------------------------------------------
    # Finalize
    # ------------------------------------------------------------------

    async def finalize(
        self,
        session_id: str,
        state: PipelineStateEnum,
        error: str | None = None,
    ) -> None:
        """Mark the pipeline as completed/failed/cancelled."""
        now = time.time()
        raw = await self.get_session(session_id)
        started = float(raw["started_at"]) if raw and raw.get("started_at") else now
        duration = round((now - started) * 1000, 2)

        fields: Dict[str, str] = {
            "state": state.value,
            "current_agent": "",
            "finished_at": str(now),
            "duration_ms": str(duration),
        }
        if error:
            fields["error"] = error
        await self._update(session_id, fields)
        logger.info(f"Orchestrator session finalized: {session_id} -> {state.value} ({duration}ms)")

    # ------------------------------------------------------------------
    # Checkpoint Management (for human-in-the-loop and retry)
    # ------------------------------------------------------------------

    async def save_checkpoint(
        self,
        session_id: str,
        agent_name: str,
        checkpoint_data: Dict[str, Any],
    ) -> None:
        """
        Save a checkpoint for an agent.
        
        Checkpoints allow resuming from specific points and enable human review.
        
        Args:
            session_id: Session identifier
            agent_name: Name of the agent
            checkpoint_data: Intermediate state to save
        """
        raw = await self.get_session(session_id)
        if raw is None:
            logger.warning(f"Cannot save checkpoint; session {session_id} not found")
            return
        
        checkpoints = json.loads(raw.get("checkpoints", "{}"))
        checkpoints[agent_name] = checkpoint_data
        
        await self._update(session_id, {
            "checkpoints": json.dumps(checkpoints),
        })
        logger.info(f"Checkpoint saved for agent '{agent_name}' in session {session_id}")

    async def get_checkpoint(self, session_id: str, agent_name: str) -> Dict[str, Any] | None:
        """
        Retrieve checkpoint data for an agent.
        
        Returns:
            Checkpoint data dict, or None if no checkpoint exists
        """
        raw = await self.get_session(session_id)
        if raw is None:
            return None
        
        checkpoints = json.loads(raw.get("checkpoints", "{}"))
        return checkpoints.get(agent_name)

    async def increment_retry_count(self, session_id: str, agent_name: str) -> int:
        """
        Increment and return retry count for an agent.
        
        Returns:
            New retry count (1 = first retry, 2 = second retry, etc.)
        """
        raw = await self.get_session(session_id)
        if raw is None:
            logger.warning(f"Cannot increment retry; session {session_id} not found")
            return 0
        
        retry_counts = json.loads(raw.get("retry_counts", "{}"))
        current = retry_counts.get(agent_name, 0)
        new_count = current + 1
        retry_counts[agent_name] = new_count
        
        await self._update(session_id, {
            "retry_counts": json.dumps(retry_counts),
        })
        logger.info(f"Agent '{agent_name}' retry count: {new_count} in session {session_id}")
        return new_count

    async def get_retry_count(self, session_id: str, agent_name: str) -> int:
        """Get current retry count for an agent."""
        raw = await self.get_session(session_id)
        if raw is None:
            return 0
        
        retry_counts = json.loads(raw.get("retry_counts", "{}"))
        return retry_counts.get(agent_name, 0)

    async def pause_session(self, session_id: str, agent_name: str) -> None:
        """
        Pause session for human-in-the-loop intervention.
        
        Args:
            session_id: Session to pause
            agent_name: Agent that triggered the pause
        """
        await self._update(session_id, {
            "paused": "true",
            "paused_at_agent": agent_name,
        })
        logger.info(f"Session {session_id} paused at agent '{agent_name}'")

    async def resume_session(self, session_id: str) -> None:
        """Resume a paused session."""
        await self._update(session_id, {
            "paused": "false",
            "paused_at_agent": "",
        })
        logger.info(f"Session {session_id} resumed")

    async def is_paused(self, session_id: str) -> bool:
        """Check if session is paused."""
        raw = await self.get_session(session_id)
        if raw is None:
            return False
        return raw.get("paused", "false") == "true"

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    @staticmethod
    async def delete_session(session_id: str) -> None:
        redis = await get_redis()
        await redis.delete(f"{_SESSION_PREFIX}:{session_id}")
        logger.info(f"Orchestrator session deleted: {session_id}")


# Module-level singleton
orchestrator_session_manager = OrchestratorSessionManager()
