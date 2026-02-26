"""
Orchestrator Tracking API
=========================

Clean API for tracking sessions, checkpoints, agents, and
human-in-the-loop (HITL) interrupt management.
"""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional

from ..services.session_service import OrchestratorService
from ..schemas import OrchestratorStatusResponse
from ..hitl import human_loop_manager, InterruptState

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


# ---------------------------------------------------------------------------
# HITL (Human-in-the-Loop) Endpoints
# ---------------------------------------------------------------------------

class ResumeRequest(BaseModel):
    """Request body for resuming a paused interrupt."""
    interrupt_id: str = Field(..., description="ID of the interrupt to resolve")
    value: Any = Field(..., description="User's response value")


class CancelInterruptRequest(BaseModel):
    """Request body for cancelling a specific interrupt."""
    interrupt_id: str = Field(..., description="ID of the interrupt to cancel")


@router.post("/sessions/{session_id}/resume")
async def resume_session(session_id: str, body: ResumeRequest) -> Dict[str, Any]:
    """
    Submit the user's response to a pending HITL interrupt.

    The pipeline resumes automatically once the interrupt is resolved.

    Request body::

        {
            "interrupt_id": "int_abc123def456",
            "value": true  // or string, list, etc. depending on interrupt kind
        }

    Returns:
        - resolved: True if the interrupt was pending and resolved
        - interrupt_id: Echo of the resolved interrupt ID
    """
    success = await human_loop_manager.resolve_interrupt(
        interrupt_id=body.interrupt_id,
        value=body.value,
    )
    if not success:
        raise HTTPException(
            status_code=409,
            detail=f"Interrupt {body.interrupt_id} is not pending or does not exist",
        )
    return {
        "resolved": True,
        "interrupt_id": body.interrupt_id,
        "session_id": session_id,
    }


@router.post("/sessions/{session_id}/cancel")
async def cancel_session_interrupts(
    session_id: str,
    body: Optional[CancelInterruptRequest] = None,
) -> Dict[str, Any]:
    """
    Cancel pending HITL interrupts for a session.

    If ``interrupt_id`` is provided in the body, cancels that specific
    interrupt.  Otherwise, cancels **all** pending interrupts for the
    session.

    Returns:
        - cancelled: Number of interrupts cancelled
    """
    if body and body.interrupt_id:
        success = await human_loop_manager.cancel_interrupt(body.interrupt_id)
        return {
            "cancelled": 1 if success else 0,
            "session_id": session_id,
        }

    count = await human_loop_manager.cancel_all_for_session(session_id)
    return {
        "cancelled": count,
        "session_id": session_id,
    }


@router.get("/sessions/{session_id}/interrupts")
async def get_session_interrupts(
    session_id: str,
    status: Optional[str] = Query(None, description="Filter by status: pending, resolved, timed_out, cancelled"),
) -> Dict[str, Any]:
    """
    Get all HITL interrupts for a session.

    Optionally filter by status (pending, resolved, timed_out, cancelled).

    Returns:
        - session_id
        - interrupts: List of interrupt state objects
        - count: Total number of interrupts returned
    """
    if status == "pending":
        states = await human_loop_manager.get_pending_for_session(session_id)
    else:
        states = await human_loop_manager.get_all_for_session(session_id)
        if status:
            states = [s for s in states if s.status.value == status]

    return {
        "session_id": session_id,
        "interrupts": [s.model_dump() for s in states],
        "count": len(states),
    }

