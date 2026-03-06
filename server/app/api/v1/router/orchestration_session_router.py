"""
Orchestration Session Router — Read-Only Tracking & Inspection
==============================================================

GET endpoints for inspecting session status, agent progress,
checkpoints, LangGraph checkpoint history, and HITL interrupts.

Pipeline execution (run, resume, cancel, pause) lives in
``orchestration_router``.
"""

from typing import Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.security import verify_token
from app.models.database import get_db
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService
from app.orchestrator.services.session_service import OrchestratorService
from app.orchestrator.schemas import OrchestratorStatusResponse
from app.orchestrator.hitl import human_loop_manager
from app.orchestrator.context import context_service
from app.orchestrator.engine.session_manager import OrchestratorSessionManager
from app.orchestrator.utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

router = APIRouter(prefix="/orchestrator", tags=["Orchestrator - Sessions"])


# ------------------------------------------------------------------
# Session Status
# ------------------------------------------------------------------

@router.get("/sessions/{session_id}")
async def get_session_status(
    session_id: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> OrchestratorStatusResponse:
    """
    Get complete session status including current state and progress.

    Returns session_id, pipeline_name, state, current_agent,
    progress_pct, agent_results, and error (if failed).
    """
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    status = await OrchestratorService.get_session_status(session_id)
    if not status:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return status


# ------------------------------------------------------------------
# Checkpoints
# ------------------------------------------------------------------

@router.get("/sessions/{session_id}/checkpoints")
async def get_session_checkpoints(
    session_id: str,
    project_uid: Optional[str] = Query(None, description="Filter by project_uid"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """Get all checkpoints for a session."""
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    result = await OrchestratorService.get_checkpoints(session_id, project_uid)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return result


# ------------------------------------------------------------------
# Agent Tracking
# ------------------------------------------------------------------

@router.get("/sessions/{session_id}/agents")
async def get_agent_tracking(
    session_id: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """Track all agents in a session with their execution details."""
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    agents = await OrchestratorService.get_agent_tracking(session_id)
    if agents is None:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    return {"session_id": session_id, "agents": agents}


@router.get("/sessions/{session_id}/agents/{agent_name}")
async def get_agent_result(
    session_id: str,
    agent_name: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """Get a single agent's result from a session."""
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    result = await OrchestratorService.get_agent_result(session_id, agent_name)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"Agent '{agent_name}' not found in session {session_id}",
        )
    return {"session_id": session_id, "agent": result}


# ------------------------------------------------------------------
# Session Cleanup
# ------------------------------------------------------------------

@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, str]:
    """Delete a session from Redis (cleanup old / test sessions)."""
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    await OrchestratorService.delete_session(session_id)
    return {"detail": f"Session {session_id} deleted"}


# ------------------------------------------------------------------
# Project-level queries
# ------------------------------------------------------------------

@router.get("/projects/{project_uid}/sessions")
async def get_project_sessions(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """Get all orchestrator sessions for a project."""
    user = UserService(db).get_user_from_user_info(user_info)
    ProjectService(db).get_project_by_uuid_and_user_id(project_uid, user.id)

    sessions = await OrchestratorService.get_project_sessions(project_uid)
    return {"project_uid": project_uid, "sessions": sessions}


@router.get("/projects/{project_uid}/checkpoints")
async def get_project_checkpoints(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """Get orchestrator checkpoints for a project (excludes context/generation)."""
    user = UserService(db).get_user_from_user_info(user_info)
    ProjectService(db).get_project_by_uuid_and_user_id(project_uid, user.id)

    checkpoints = await OrchestratorService.get_project_checkpoints(project_uid)
    return {"project_uid": project_uid, "checkpoints": checkpoints}


# ------------------------------------------------------------------
# LangGraph Checkpoint Inspection (dual-layer: Redis L1 + PostgreSQL L2)
# ------------------------------------------------------------------

@router.get("/sessions/{session_id}/checkpoint")
async def get_langgraph_checkpoint(
    session_id: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Get the latest LangGraph checkpoint for a session.

    Returns the actual graph state snapshot stored by the dual-layer
    checkpointer (Redis L1, PostgreSQL L2).
    """
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    checkpoint = await OrchestratorService.get_langgraph_checkpoint(session_id)
    if checkpoint is None:
        raise HTTPException(
            status_code=404,
            detail=f"No LangGraph checkpoint found for session {session_id}",
        )
    return {"session_id": session_id, "checkpoint": checkpoint}


@router.get("/sessions/{session_id}/checkpoint/history")
async def get_langgraph_checkpoint_history(
    session_id: str,
    limit: int = Query(20, ge=1, le=100, description="Max checkpoints to return"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """List LangGraph checkpoint history for a session (newest first)."""
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

    history = await OrchestratorService.get_langgraph_checkpoint_history(
        session_id, limit=limit,
    )
    return {
        "session_id": session_id,
        "checkpoints": history,
        "count": len(history),
    }


# ------------------------------------------------------------------
# Interrupt Inspection (read-only)
# ------------------------------------------------------------------

@router.get("/sessions/{session_id}/interrupts")
async def get_session_interrupts(
    session_id: str,
    status: Optional[str] = Query(
        None, description="Filter by status: pending, resolved, timed_out, cancelled"
    ),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Get all HITL interrupts for a session.

    Optionally filter by status.
    """
    user = UserService(db).get_user_from_user_info(user_info)
    session = await OrchestratorSessionManager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")
    if str(session.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Access denied — session belongs to another user")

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


# ------------------------------------------------------------------
# Context Inspection (Dual-Layer: Redis L1 + Postgres L2)
# ------------------------------------------------------------------

@router.get("/projects/{project_uid}/context")
async def get_project_context(
    project_uid: str,
    workspace_id: Optional[int] = Query(None, description="Workspace ID"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Get **all** saved orchestrator context phases for a project.

    Returns a dict of ``{ phase_name: phase_data }`` from the dual-layer
    store (Redis L1 first, Postgres L2 fallback).
    """
    user = UserService(db).get_user_from_user_info(user_info)
    ProjectService(db).get_project_by_uuid_and_user_id(project_uid, user.id)

    data = await context_service.read_all(
        project_uid=project_uid,
        user_id=user.id,
        workspace_id=workspace_id,
    )
    return {
        "project_uid": project_uid,
        "phases": data,
        "phase_count": len(data),
    }


@router.get("/projects/{project_uid}/context/{phase}")
async def get_project_phase_context(
    project_uid: str,
    phase: str,
    workspace_id: Optional[int] = Query(None, description="Workspace ID"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Get saved context for a **single phase** (e.g. ``design``, ``frontend``).

    Returns the raw data dict stored by the agent, or empty ``{}`` if
    no context exists yet for that phase.
    """
    user = UserService(db).get_user_from_user_info(user_info)
    ProjectService(db).get_project_by_uuid_and_user_id(project_uid, user.id)

    data = await context_service.read_phase(
        project_uid=project_uid,
        phase=phase,
        user_id=user.id,
        workspace_id=workspace_id,
    )
    return {
        "project_uid": project_uid,
        "phase": phase,
        "data": data,
        "found": bool(data),
    }


@router.get("/projects/{project_uid}/context-snapshot")
async def get_project_context_snapshot(
    project_uid: str,
    workspace_id: Optional[int] = Query(None, description="Workspace ID"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Get a full ``AgentContextSnapshot`` — every phase with metadata
    (trace_id, session_id, timestamps, version).

    Useful for debugging to see exactly what each agent stored.
    """
    user = UserService(db).get_user_from_user_info(user_info)
    ProjectService(db).get_project_by_uuid_and_user_id(project_uid, user.id)

    snapshot = await context_service.get_snapshot(
        project_uid=project_uid,
        user_id=user.id,
        workspace_id=workspace_id,
    )
    return {
        "project_uid": project_uid,
        "updated_at": snapshot.updated_at.isoformat(),
        "phases": {
            name: pc.model_dump(mode="json")
            for name, pc in snapshot.phases.items()
        },
        "phase_count": len(snapshot.phases),
    }
