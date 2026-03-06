"""
Orchestrator Service Layer
===========================

Clean service for API operations.
Wraps session_manager and provides API-friendly responses.
"""
from typing import Dict, Any, List, Optional

from ..engine.session_manager import OrchestratorSessionManager
from ..engine.checkpointer import get_checkpointer, get_checkpoint_status
from ..schemas import OrchestratorStatusResponse, AgentResult
from app.services.v1.session_service import SessionService
from app.core.redis_client import get_redis
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class OrchestratorService:
    """Service layer for orchestrator API operations"""
    
    @staticmethod
    async def get_session_status(session_id: str) -> Optional[OrchestratorStatusResponse]:
        """
        Get complete session status.
        
        Args:
            session_id: Orchestrator session ID
            
        Returns:
            OrchestratorStatusResponse or None if not found
        """
        return await OrchestratorSessionManager.get_status(session_id)
    
    @staticmethod
    async def get_agent_result(session_id: str, agent_name: str) -> Optional[Dict[str, Any]]:
        """
        Get a single agent's result from a session.

        Returns the agent result dict (sanitised) or None if session/agent not found.
        """
        status = await OrchestratorSessionManager.get_status(session_id)
        if status is None:
            return None
        for ar in status.agent_results:
            if ar.agent_name == agent_name:
                return ar.model_dump()
        return None

    @staticmethod
    async def delete_session(session_id: str) -> None:
        """Delete a session from Redis."""
        await OrchestratorSessionManager.delete_session(session_id)

    @staticmethod
    async def get_checkpoints(session_id: str, project_uid: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Get all checkpoints for a session.
        
        Args:
            session_id: Orchestrator session ID
            project_uid: Optional project filter for validation
            
        Returns:
            Dict with session_id, project_uid, and checkpoints; or None if not found
        """
        raw = await OrchestratorSessionManager.get_session(session_id)
        if not raw:
            return None
        
        # Validate project_uid if provided
        if project_uid and raw.get("project_uid") != project_uid:
            logger.warning(f"Session {session_id} does not belong to project {project_uid}")
            return None
        
        import json
        checkpoints = json.loads(raw.get("checkpoints", "{}"))
        
        return {
            "session_id": session_id,
            "project_uid": raw.get("project_uid"),
            "checkpoints": checkpoints
        }
    
    @staticmethod
    async def get_agent_tracking(session_id: str) -> Optional[List[Dict[str, Any]]]:
        """
        Get agent execution tracking for a session.
        
        Args:
            session_id: Orchestrator session ID
            
        Returns:
            List of agent execution details or None if session not found
        """
        status = await OrchestratorSessionManager.get_status(session_id)
        if not status:
            return None
        
        # Get retry counts
        raw = await OrchestratorSessionManager.get_session(session_id)
        import json
        retry_counts = json.loads(raw.get("retry_counts", "{}"))
        
        # Build agent tracking from agent_results
        agent_tracking = []
        for result in status.agent_results:
            agent_tracking.append({
                "agent_name": result.agent_name,
                "state": result.state.value,
                "retry_count": retry_counts.get(result.agent_name, 0),
                "output": result.output,
                "error": result.error,
                "duration_ms": result.duration_ms
            })
        
        return agent_tracking
    
    @staticmethod
    async def get_project_sessions(project_uid: str) -> List[Dict[str, Any]]:
        """
        Get all orchestrator sessions for a project.
        
        Args:
            project_uid: Project UID
            
        Returns:
            List of session summaries
        """
        redis = await get_redis()
        
        # Scan for all orchestrator session keys
        sessions = []
        async for key in redis.scan_iter(match="orch:session:*"):
            session_data = await redis.hgetall(key)
            
            # Filter by project_uid
            if session_data.get("project_uid") == project_uid:
                sessions.append({
                    "session_id": session_data.get("session_id"),
                    "pipeline_name": session_data.get("pipeline_name"),
                    "state": session_data.get("state"),
                    "started_at": session_data.get("started_at"),
                    "finished_at": session_data.get("finished_at"),
                    "progress_pct": int(session_data.get("progress_pct", 0))
                })
        
        # Sort by started_at descending (newest first)
        sessions.sort(key=lambda x: x.get("started_at", ""), reverse=True)
        
        return sessions
    
    @staticmethod
    async def get_project_checkpoints(project_uid: str) -> Dict[str, Any]:
        """
        Get orchestrator checkpoints for a project from SessionService.
        
        Returns only orchestrator checkpoints (not context_generation or website_generation).
        
        Args:
            project_uid: Project UID
            
        Returns:
            Dict with orchestrator checkpoints only
        """
        all_checkpoints = await SessionService.get_all_checkpoints(project_uid)
        
        # Extract only orchestrator checkpoints
        orchestrator_checkpoints = {}
        if all_checkpoints and "orchestrator" in all_checkpoints:
            orchestrator_checkpoints = all_checkpoints["orchestrator"]
        
        return orchestrator_checkpoints

    # ------------------------------------------------------------------
    # LangGraph Checkpoint Inspection (dual-layer: Redis L1 + PG L2)
    # ------------------------------------------------------------------

    @staticmethod
    async def get_langgraph_checkpoint(session_id: str) -> Optional[Dict[str, Any]]:
        """
        Get the latest LangGraph checkpoint for a session.

        This returns the actual graph state snapshot stored in
        Redis (L1) / PostgreSQL (L2) by the DualLayerCheckpointer.

        Args:
            session_id: Orchestrator session ID (used as thread_id)

        Returns:
            Checkpoint info dict or None if no checkpoint exists
        """
        try:
            checkpointer = await get_checkpointer()
            return await checkpointer.get_latest_checkpoint(session_id)
        except Exception as e:
            logger.error(f"Failed to get LangGraph checkpoint: {e}")
            return None

    @staticmethod
    async def get_langgraph_checkpoint_history(
        session_id: str,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """
        List LangGraph checkpoint history for a session (newest first).

        Uses PostgreSQL as the authoritative source (has complete history).

        Args:
            session_id: Orchestrator session ID (used as thread_id)
            limit: Max checkpoints to return

        Returns:
            List of checkpoint info dicts
        """
        try:
            checkpointer = await get_checkpointer()
            return await checkpointer.get_checkpoint_history(session_id, limit=limit)
        except Exception as e:
            logger.error(f"Failed to list LangGraph checkpoint history: {e}")
            return []
