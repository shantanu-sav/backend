"""
Orchestration Router — Pipeline Execution & HITL Control
=========================================================

POST endpoints that **mutate** pipeline state:

- ``POST /run``                          — trigger a new pipeline
- ``POST /sessions/{id}/resume``         — submit HITL human response
- ``POST /sessions/{id}/cancel``         — cancel pending interrupts
- ``POST /sessions/{id}/pause``          — pause a running session
- ``POST /sessions/{id}/unpause``        — unpause a paused session
- ``POST /sessions/{id}/agents/{n}/reset-retry`` — reset retry counter
- ``GET  /sessions/{id}/retry-counts``   — retry counters (read, but lives here for co-location)
- ``GET  /health``                       — orchestrator health + checkpointer status

Read-only session inspection lives in ``orchestration_session_router``.
"""

import json
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import verify_token
from app.models.database import get_db
from app.services.v1.user_service import UserService
from app.orchestrator.engine.agent_factory import agent_factory
from app.orchestrator.engine.session_manager import (
    OrchestratorSessionManager,
    orchestrator_session_manager,
)
from app.orchestrator.engine.checkpointer import get_checkpoint_status
from app.orchestrator.hitl import human_loop_manager
from app.orchestrator.services.session_service import OrchestratorService
from app.orchestrator.services.orchestration_streaming_service import OrchestrationStreamingService
from app.workers.orchestrator_worker import run_pipeline, resume_pipeline
from app.orchestrator.utils.trace import get_trace_id as _get_trace_id, TraceContextLogger

logger = TraceContextLogger(__name__)

router = APIRouter(prefix="/orchestrator", tags=["Orchestrator"])


def _get_all_agents() -> List[str]:
    """Return the ordered list of registered agent names from the factory.

    This replaces the old hardcoded ``ALL_AGENTS`` list so that adding or
    removing an agent only requires a change in ``setup_agents()``.
    """
    return agent_factory.list_available()


# ------------------------------------------------------------------
# Request / Response models
# ------------------------------------------------------------------

class RunPipelineRequest(BaseModel):
    """Request body for POST /orchestrator/run"""
    prompt: str = Field(default="", description="User prompt describing what to build (required for new runs)")
    project_uid: str = Field(..., description="Project UID to run the pipeline for")
    agent_names: Optional[List[str]] = Field(
        default=None,
        description="Agents to run (defaults to ALL agents). Order matters.",
    )
    pipeline_name: str = Field(default="full_pipeline", description="Pipeline name")
    stop_on_failure: bool = Field(default=True, description="Stop pipeline if an agent fails")
    metadata: Optional[Dict[str, Any]] = Field(default=None, description="Extra metadata")
    # Resume / reconnect fields
    session_id: Optional[str] = Field(
        default=None,
        description="Existing session ID to reconnect to (skip pipeline creation)",
    )
    last_event_id: Optional[str] = Field(
        default=None,
        description="Last received Redis Stream event ID — replays from here then goes live",
    )


class RunPipelineResponse(BaseModel):
    """Response for POST /orchestrator/run"""
    session_id: str
    pipeline_name: str
    agents: List[str]
    status: str = "started"
    message: str


class PauseSessionRequest(BaseModel):
    """Request to pause a running session."""
    agent_name: str = Field(..., description="Agent that triggered the pause")
    reason: str = Field(default="", description="Optional reason for pausing")


class SessionControlResponse(BaseModel):
    """Response for pause/resume/unpause operations."""
    session_id: str
    success: bool
    message: str
    current_state: str
    is_paused: bool


class ResumeRequest(BaseModel):
    """Request body for resuming a pending HITL interrupt."""
    interrupt_id: str = Field(..., description="ID of the interrupt to resolve")
    value: Any = Field(..., description="User's response value")


class CancelInterruptRequest(BaseModel):
    """Request body for cancelling a specific interrupt."""
    interrupt_id: str = Field(..., description="ID of the interrupt to cancel")


class RetryCountResponse(BaseModel):
    """Response containing retry counts for agents."""
    session_id: str
    retry_counts: Dict[str, int] = Field(description="Map of agent_name -> retry_count")


# ------------------------------------------------------------------
# POST /orchestrator/run — Trigger full pipeline
# ------------------------------------------------------------------

@router.post("/run")
async def trigger_pipeline(
    body: RunPipelineRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Trigger the orchestrator pipeline **or reconnect** — returns an SSE stream.

    **New run** (no ``session_id``):
        1. Create a Redis session
        2. Enqueue ``run_pipeline`` Celery task
        3. Return SSE stream from the start

    **Reconnect / resume** (``session_id`` + optional ``last_event_id``):
        1. Skip session creation & task enqueue
        2. Replay missed events from Redis Stream (if ``last_event_id`` provided)
        3. Subscribe to live events

    First SSE event is always ``connected`` containing session metadata.
    """

    # ── Reconnect to existing session ─────────────────────────────
    if body.session_id:
        authenticated_user = UserService(db).get_user_from_user_info(user_info)
        authenticated_uid = authenticated_user.id
        logger.info(
            f"♻️ POST /orchestrator/run — reconnect session={body.session_id} "
            f"last_event_id={body.last_event_id} user={authenticated_uid}"
        )

        # Verify session exists
        session = await OrchestratorSessionManager.get_session(body.session_id)
        if not session:
            raise HTTPException(
                status_code=404,
                detail=f"Session {body.session_id} not found",
            )

        return StreamingResponse(
            OrchestrationStreamingService.stream_events(
                session_id=body.session_id,
                user_id=authenticated_uid,
                last_event_id=body.last_event_id,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*",
                "X-Session-ID": body.session_id,
            },
        )

    # ── New pipeline run ──────────────────────────────────────────
    if not body.prompt:
        raise HTTPException(
            status_code=422,
            detail="'prompt' is required when starting a new pipeline run.",
        )

    agents = body.agent_names or _get_all_agents()

    # Derive the trusted user_id from the DB via JWT — never trust the body.
    authenticated_user = UserService(db).get_user_from_user_info(user_info)
    authenticated_uid = authenticated_user.id

    # ── Duplicate run protection ──────────────────────────────────
    # Scan for an active pipeline on this project to prevent duplicates.
    # Active = any state that is not terminal (done, failed, cancelled).
    _TERMINAL_STATES = {"done", "failed", "cancelled"}
    existing_sessions = await OrchestratorService.get_project_sessions(body.project_uid)
    for s in existing_sessions:
        if s.get("state") and s["state"] not in _TERMINAL_STATES:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Pipeline already {s['state']} for project {body.project_uid} "
                    f"(session {s['session_id']}). Wait for completion or reconnect "
                    f"with session_id={s['session_id']}."
                ),
            )

    logger.info(
        f"🚀 POST /orchestrator/run — prompt={body.prompt[:80]!r} "
        f"project={body.project_uid} user={authenticated_uid} agents={agents}"
    )

    # Create session in Redis
    session_id = await OrchestratorSessionManager.create_session(
        project_uid=body.project_uid,
        user_id=authenticated_uid,
        pipeline_name=body.pipeline_name,
        prompt=body.prompt,
        agent_names=agents,
        metadata=body.metadata,
    )

    # Propagate trace_id generated by the middleware so the Celery
    # worker uses the same trace across the full request lifecycle.
    _trace_id = _get_trace_id()

    # Enqueue the pipeline as a Celery task
    try:
        task = run_pipeline.delay(
            session_id=session_id,
            pipeline_name=body.pipeline_name,
            agent_names=agents,
            prompt=body.prompt,
            project_uid=body.project_uid,
            user_id=authenticated_uid,
            stop_on_failure=body.stop_on_failure,
            metadata=body.metadata,
            trace_id=_trace_id,
        )
        logger.info(
            f"✅ Session {session_id} created — Celery task {task.id} enqueued"
        )
    except Exception as exc:
        logger.error(f"❌ Failed to enqueue pipeline task: {exc}", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Task queue unavailable. Please retry shortly.",
        )

    # Return SSE stream — first event carries session metadata,
    # then live pipeline events from Redis.
    return StreamingResponse(
        OrchestrationStreamingService.stream_events(
            session_id=session_id,
            user_id=authenticated_uid,
            last_event_id=None,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
            "X-Session-ID": session_id,
        },
    )


# ------------------------------------------------------------------
# HITL Resume — submit user response to a pending interrupt
# ------------------------------------------------------------------

@router.post("/sessions/{session_id}/resume")
async def resume_session_hitl(
    session_id: str,
    body: ResumeRequest,
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Submit the user's response to a pending HITL interrupt via **Celery**.

    1. Mark the interrupt as resolved in Redis
    2. Read session data to rebuild the PipelineConfig
    3. Enqueue ``resume_pipeline`` Celery task
    4. Return immediately
    """
    # 1. Mark interrupt as resolved
    await human_loop_manager.resolve_interrupt(
        interrupt_id=body.interrupt_id,
        value=body.value,
    )

    # 2. Read session data
    session_data = await OrchestratorSessionManager.get_session(session_id)
    if not session_data:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    agent_names = json.loads(session_data.get("agent_names", "[]"))
    pipeline_name = session_data.get("pipeline_name", "full_pipeline")
    prompt = session_data.get("prompt", "")
    project_uid = session_data.get("project_uid", "")
    user_id = int(session_data.get("user_id", 0))

    # 3. Enqueue the resume as a Celery task
    _trace_id = _get_trace_id()

    try:
        task = resume_pipeline.delay(
            session_id=session_id,
            pipeline_name=pipeline_name,
            agent_names=agent_names,
            resume_value=body.value,
            prompt=prompt,
            project_uid=project_uid,
            user_id=user_id,
            trace_id=_trace_id,
        )
        logger.info(f"✅ Resume enqueued: session={session_id} task={task.id}")
    except Exception as exc:
        logger.error(f"❌ Failed to enqueue resume task: {exc}", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Task queue unavailable. Please retry shortly.",
        )

    return {
        "resumed": True,
        "interrupt_id": body.interrupt_id,
        "session_id": session_id,
        "message": "Pipeline resume enqueued via Celery task",
    }


# ------------------------------------------------------------------
# Cancel interrupts
# ------------------------------------------------------------------

@router.post("/sessions/{session_id}/cancel")
async def cancel_session_interrupts(
    session_id: str,
    body: Optional[CancelInterruptRequest] = None,
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Cancel pending HITL interrupts for a session.

    If ``interrupt_id`` is provided, cancels that specific interrupt.
    Otherwise cancels **all** pending interrupts for the session.
    """
    if body and body.interrupt_id:
        success = await human_loop_manager.cancel_interrupt(body.interrupt_id)
        return {"cancelled": 1 if success else 0, "session_id": session_id}

    count = await human_loop_manager.cancel_all_for_session(session_id)
    return {"cancelled": count, "session_id": session_id}


# ------------------------------------------------------------------
# Pause / Unpause
# ------------------------------------------------------------------

@router.post("/sessions/{session_id}/pause", response_model=SessionControlResponse)
async def pause_session(
    session_id: str,
    request: PauseSessionRequest,
    user_info: dict = Depends(verify_token),
):
    """Pause a running orchestrator session for human review."""
    try:
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

        if await orchestrator_session_manager.is_paused(session_id):
            return SessionControlResponse(
                session_id=session_id,
                success=True,
                message="Session is already paused",
                current_state=session["state"],
                is_paused=True,
            )

        await orchestrator_session_manager.pause_session(session_id, request.agent_name)
        logger.info(
            f"Session {session_id} paused by user {user_info.get('user_id')} "
            f"at agent '{request.agent_name}': {request.reason}"
        )

        return SessionControlResponse(
            session_id=session_id,
            success=True,
            message=f"Session paused at agent '{request.agent_name}'",
            current_state=session["state"],
            is_paused=True,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to pause session {session_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to pause session: {e}")


@router.post("/sessions/{session_id}/unpause", response_model=SessionControlResponse)
async def unpause_session(
    session_id: str,
    user_info: dict = Depends(verify_token),
):
    """Unpause a paused orchestrator session so execution can continue."""
    try:
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

        if not await orchestrator_session_manager.is_paused(session_id):
            return SessionControlResponse(
                session_id=session_id,
                success=True,
                message="Session is not paused",
                current_state=session["state"],
                is_paused=False,
            )

        await orchestrator_session_manager.resume_session(session_id)
        logger.info(f"Session {session_id} unpaused by user {user_info.get('user_id')}")

        return SessionControlResponse(
            session_id=session_id,
            success=True,
            message="Session resumed successfully",
            current_state=session["state"],
            is_paused=False,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to unpause session {session_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to unpause session: {e}")


# ------------------------------------------------------------------
# Retry management
# ------------------------------------------------------------------

@router.get("/sessions/{session_id}/retry-counts", response_model=RetryCountResponse)
async def get_retry_counts(
    session_id: str,
    user_info: dict = Depends(verify_token),
):
    """Get retry counts for all agents in a session."""
    try:
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

        retry_counts = json.loads(session.get("retry_counts", "{}"))
        return RetryCountResponse(session_id=session_id, retry_counts=retry_counts)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get retry counts for {session_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to retrieve retry counts: {e}")


@router.post("/sessions/{session_id}/agents/{agent_name}/reset-retry")
async def reset_agent_retry(
    session_id: str,
    agent_name: str,
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """Reset retry count for a specific agent to 0."""
    try:
        session = await orchestrator_session_manager.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

        retry_counts = json.loads(session.get("retry_counts", "{}"))
        old_count = retry_counts.get(agent_name, 0)
        retry_counts[agent_name] = 0

        await orchestrator_session_manager._update(session_id, {
            "retry_counts": json.dumps(retry_counts),
        })

        logger.info(
            f"Reset retry count for '{agent_name}' in {session_id} "
            f"({old_count} → 0)"
        )
        return {
            "session_id": session_id,
            "agent_name": agent_name,
            "old_count": old_count,
            "new_count": 0,
            "message": "Retry count reset successfully",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to reset retry count for {agent_name}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to reset retry count: {e}")


# ------------------------------------------------------------------
# Health
# ------------------------------------------------------------------

@router.get("/health")
async def health_check() -> Dict[str, Any]:
    """Health check — includes checkpointer status."""
    checkpoint_info = await get_checkpoint_status()
    return {
        "status": "healthy",
        "service": "orchestrator",
        "checkpointer": checkpoint_info,
    }
