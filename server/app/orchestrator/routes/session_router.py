"""
Orchestrator Tracking API
=========================

Clean API for tracking sessions, checkpoints, and agents.
Only essential endpoints - no overhead.
"""
from fastapi import APIRouter, HTTPException, Query
from typing import Dict, Any, List, Optional

from ..services.session_service import OrchestratorService
from ..schemas import OrchestratorStatusResponse

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"])


@router.get("/sessions/{session_id}")
async def get_session_status(session_id: str) -> OrchestratorStatusResponse:
    """
    Get complete session status including current state and progress.
    
    Returns:
        - session_id, pipeline_name, state
        - current_agent, progress_pct
        - agent_results (all completed/failed agents)
        - error (if failed)
    """
    status = await OrchestratorService.get_session_status(session_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return status


@router.get("/sessions/{session_id}/checkpoints")
async def get_session_checkpoints(
    session_id: str,
    project_uid: Optional[str] = Query(None, description="Filter by project_uid for accurate results")
) -> Dict[str, Any]:
    """
    Get all checkpoints for a session.
    
    Optional project_uid filter ensures accurate results by validating session belongs to project.
    
    Returns:
        {
            "session_id": "orch_abc123",
            "project_uid": "proj_xyz",
            "checkpoints": {
                "agent_name": {
                    "status": "completed",
                    "data": {...},
                    "started_at": "...",
                    "retry_count": 0
                }
            }
        }
    """
    result = await OrchestratorService.get_checkpoints(session_id, project_uid)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    
    return result


@router.get("/sessions/{session_id}/agents")
async def get_agent_tracking(session_id: str) -> Dict[str, Any]:
    """
    Track all agents in a session with their execution details.
    
    Returns:
        {
            "session_id": "orch_abc123",
            "agents": [
                {
                    "agent_name": "planner_agent",
                    "state": "completed",
                    "retry_count": 0,
                    "output": {...},
                    "error": null
                }
            ]
        }
    """
    agents = await OrchestratorService.get_agent_tracking(session_id)
    if agents is None:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    
    return {
        "session_id": session_id,
        "agents": agents
    }


@router.get("/projects/{project_uid}/sessions")
async def get_project_sessions(project_uid: str) -> Dict[str, Any]:
    """
    Get all orchestrator sessions for a project.
    
    Useful for tracking all pipeline executions for a specific project.
    
    Returns:
        {
            "project_uid": "proj_xyz",
            "sessions": [
                {
                    "session_id": "orch_abc123",
                    "pipeline_name": "website_builder",
                    "state": "completed",
                    "started_at": "..."
                }
            ]
        }
    """
    sessions = await OrchestratorService.get_project_sessions(project_uid)
    return {
        "project_uid": project_uid,
        "sessions": sessions
    }


@router.get("/projects/{project_uid}/checkpoints")
async def get_project_checkpoints(project_uid: str) -> Dict[str, Any]:
    """
    Get orchestrator checkpoints for a project.
    
    Returns ONLY orchestrator checkpoints (not context_generation or website_generation).
    
    Returns:
        {
            "project_uid": "proj_xyz",
            "checkpoints": {
                "planner_agent": {
                    "status": "completed",
                    "timestamp": 1708862400
                },
                "code_gen_agent": {
                    "status": "running",
                    "timestamp": 1708862425
                }
            }
        }
    """
    checkpoints = await OrchestratorService.get_project_checkpoints(project_uid)
    return {
        "project_uid": project_uid,
        "checkpoints": checkpoints
    }


@router.get("/health")
async def health_check() -> Dict[str, str]:
    """Quick health check for orchestrator API"""
    return {"status": "healthy", "service": "orchestrator"}
