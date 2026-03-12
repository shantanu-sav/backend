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
from app.orchestrator.services.orchestration_streaming_service import OrchestrationStreamingService
from app.orchestrator.schemas import PipelineStateEnum
from app.workers.orchestrator_worker import run_pipeline, resume_pipeline
from app.orchestrator.utils.trace import get_trace_id as _get_trace_id, TraceContextLogger
from app.core.redis_client import redis_client
from app.core.redis_handlers import StreamHandler
from app.schemas.v1.generate import GenerateRequest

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

# GenerateRequest is imported from app.schemas.v1.generate — shared with /vibe/generate/stream.
# Orchestration-specific fields (agent_names, pipeline_name, stop_on_failure, metadata,
# last_event_id) are optional on GenerateRequest so both endpoints use one schema.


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
    request: GenerateRequest,
    interrupt_id: Optional[str] = Query(default=None, description="HITL interrupt ID to resolve (for resuming paused pipelines)"),
    resume_value: Optional[str] = Query(default=None, description="User's response value for the HITL interrupt"),
    last_event_id: Optional[str] = Query(default=None, description="Last received Redis Stream event ID for reconnect/resume"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Trigger the orchestrator pipeline or reconnect — returns an SSE stream.

    Behaviour is auto-detected from session state and ``last_event_id``:

    - **No session** → create session + enqueue Celery task (new run).
    - **Paused session + resume_value** → resume HITL pipeline.
    - **Active session + last_event_id** → reconnect and stream live events.
    - **Active session, no last_event_id** → 409 duplicate request rejected.
    - **Terminal session + last_event_id** → replay completed session events.
    - **Terminal session, no last_event_id** → clear old stream + new run.

    First SSE event is always ``connected`` containing session metadata.
    """

    # ── Validate project_uid (required for orchestration) ─────────
    if not request.project_uid:
        raise HTTPException(status_code=422, detail="'project_uid' is required.")

    # ── Authenticate ──────────────────────────────────────────────
    try:
        authenticated_user = UserService(db).get_user_from_user_info(user_info)
        authenticated_uid = authenticated_user.id
        logger.info(f"✅ Verified user {authenticated_uid} for project {request.project_uid}")
    except Exception as exc:
        logger.error(f"❌ User verification failed: {exc}", exc_info=True)
        raise HTTPException(status_code=401, detail="User verification failed")

    session_id = request.project_uid  # session_id == project_uid

    # Terminal states — pipeline is finished (no longer running)
    _TERMINAL_STATES = {
        PipelineStateEnum.DONE.value,
        PipelineStateEnum.FAILED.value,
        PipelineStateEnum.CANCELLED.value,
    }

    # ── Check existing session ────────────────────────────────────
    existing_session = await OrchestratorSessionManager.get_session(session_id)
    should_enqueue = False
    is_reconnecting = False

    if existing_session is None:
        # No session exists — always start a new pipeline
        should_enqueue = True
        logger.info(f"🆕 No existing session for project {request.project_uid}, creating new")

    elif existing_session.get("state") not in _TERMINAL_STATES:
        # Active pipeline (init / planning / generating / paused / etc.)
        if interrupt_id and resume_value is not None:
            # ── HITL Resume: user is sending their answer to an interrupt ──

            # Ownership check: session must belong to the authenticated user
            session_user_id = existing_session.get("user_id")
            if session_user_id is not None and int(session_user_id) != authenticated_uid:
                raise HTTPException(
                    status_code=403,
                    detail="You are not authorized to resume this session.",
                )

            # State check: only paused sessions can be resumed
            if existing_session.get("state") != PipelineStateEnum.PAUSED.value:
                raise HTTPException(
                    status_code=409,
                    detail=f"Session is '{existing_session.get('state')}', not paused. Cannot resume.",
                )

            logger.info(
                f"▶️ HITL resume via /run: session={session_id} "
                f"interrupt={interrupt_id} state={existing_session.get('state')}"
            )

            # 1. Mark interrupt as resolved in Redis
            resolved = await human_loop_manager.resolve_interrupt(
                interrupt_id=interrupt_id,
                value=resume_value,
            )
            if not resolved:
                raise HTTPException(
                    status_code=409,
                    detail=f"Interrupt {interrupt_id} is invalid, stale, or already resolved.",
                )

            # 2. Read session data to rebuild pipeline config
            agent_names = json.loads(existing_session.get("agent_names", "[]"))
            pipeline_name = existing_session.get("pipeline_name", "full_pipeline")
            prompt = existing_session.get("prompt", "")
            project_uid = existing_session.get("project_uid", request.project_uid)
            user_id = int(existing_session.get("user_id", authenticated_uid))

            # Use the Stream ID saved at pause time so resume SSE
            # replays only from pipeline_paused onward (no old duplicates).
            paused_event_id = existing_session.get("paused_event_id")
            if paused_event_id:
                last_event_id = paused_event_id
                logger.info(f"📍 Resume SSE will replay from paused_event_id={paused_event_id}")

            _trace_id = _get_trace_id()

            # 3. Enqueue resume Celery task
            try:
                task = resume_pipeline.delay(
                    session_id=session_id,
                    pipeline_name=pipeline_name,
                    agent_names=agent_names,
                    resume_value=resume_value,
                    prompt=prompt,
                    project_uid=project_uid,
                    user_id=user_id,
                    trace_id=_trace_id,
                )
                logger.info(f"✅ Resume enqueued via /run: session={session_id} task={task.id}")
            except Exception as exc:
                logger.error(f"❌ Failed to enqueue resume task: {exc}", exc_info=True)
                raise HTTPException(
                    status_code=503,
                    detail="Task queue unavailable. Please retry shortly.",
                )

            # 4. Return SSE stream — replays old events (approval_request,
            #    pipeline_paused, etc.) then streams live resume events.
            return StreamingResponse(
                OrchestrationStreamingService.stream_events(
                    session_id=session_id,
                    user_id=authenticated_uid,
                    last_event_id=last_event_id,
                    is_resume=True,
                ),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                    "Access-Control-Allow-Origin": "*",
                    "X-Session-ID": session_id,
                    "X-Is-Resume": "true",
                },
            )

        elif last_event_id:
            # Legitimate reconnect — stream from where client left off
            is_reconnecting = True
            logger.info(
                f"♻️ Client reconnecting to active session "
                f"(state={existing_session['state']}, last_event_id={last_event_id})"
            )
        else:
            # Duplicate concurrent request — reject
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Pipeline already {existing_session['state']} for project {request.project_uid}. "
                    f"Wait for completion or reconnect with last_event_id."
                ),
            )

    else:
        # Terminal state (done / failed / cancelled)
        if last_event_id:
            # Replay finished session
            is_reconnecting = True
            logger.info(
                f"📼 Replaying terminal session (state={existing_session['state']}, "
                f"last_event_id={last_event_id})"
            )
        else:
            # New run on a completed/failed project — start fresh
            should_enqueue = True
            logger.info(
                f"🆕 Terminal session found (state={existing_session['state']}), "
                f"starting new pipeline for project {request.project_uid}"
            )

    # ── Reconnect path (stream only, no enqueue) ─────────────────
    if is_reconnecting:
        logger.info(
            f"♻️ POST /orchestrator/run — reconnect project={request.project_uid} "
            f"last_event_id={last_event_id} user={authenticated_uid}"
        )
        return StreamingResponse(
            OrchestrationStreamingService.stream_events(
                session_id=session_id,
                user_id=authenticated_uid,
                last_event_id=last_event_id,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*",
                "X-Session-ID": session_id,
                "X-Is-Reconnect": "true",
            },
        )

    # ── New pipeline run ──────────────────────────────────────────
    if not should_enqueue:
        # Should never reach here — defensive guard
        raise HTTPException(status_code=500, detail="Unexpected state: no action resolved")

    if not request.prompt:
        raise HTTPException(
            status_code=422,
            detail="'prompt' is required when starting a new pipeline run.",
        )

    agents = request.agent_names or _get_all_agents()
    pipeline_name = request.pipeline_name or "full_pipeline"
    stop_on_failure = request.stop_on_failure if request.stop_on_failure is not None else True

    # ── Validate agent names against registry ─────────────────────
    registered = set(_get_all_agents())
    unknown = [a for a in agents if a not in registered]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown agent(s): {unknown}. Available: {sorted(registered)}",
        )

    # ── Clear old event stream before new run ─────────────────────
    # Prevents stale events from a previous run leaking into the new stream.
    if existing_session is not None:
        stream_handler = StreamHandler(redis_client)
        stream_key = f"orchestration_{session_id}"
        try:
            cleared = await stream_handler.clear_stream(stream_key, stream_prefix="events")
            if cleared:
                logger.info(f"🗑️ Cleared old orchestration stream for {request.project_uid}")
            else:
                logger.info(f"ℹ️ No old stream to clear for {request.project_uid}")
        except Exception as exc:
            logger.warning(f"⚠️ Failed to clear old stream for {request.project_uid}: {exc}")

    logger.info(
        f"🚀 POST /orchestrator/run — prompt={request.prompt[:80]!r} "
        f"project={request.project_uid} user={authenticated_uid} agents={agents}"
    )

    # Create session in Redis
    session_id = await OrchestratorSessionManager.create_session(
        project_uid=request.project_uid,
        user_id=authenticated_uid,
        pipeline_name=pipeline_name,
        prompt=request.prompt,
        agent_names=agents,
        metadata=request.metadata,
    )

    # Propagate trace_id generated by the middleware so the Celery
    # worker uses the same trace across the full request lifecycle.
    _trace_id = _get_trace_id()

    # Enqueue the pipeline as a Celery task
    try:
        task = run_pipeline.delay(
            session_id=session_id,
            pipeline_name=pipeline_name,
            agent_names=agents,
            prompt=request.prompt,
            project_uid=request.project_uid,
            user_id=authenticated_uid,
            stop_on_failure=stop_on_failure,
            metadata=request.metadata,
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
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
) -> Dict[str, Any]:
    """
    Submit the user's response to a pending HITL interrupt via **Celery**.

    1. Verify session exists, is paused, and belongs to the user
    2. Mark the interrupt as resolved in Redis
    3. Read session data to rebuild the PipelineConfig
    4. Enqueue ``resume_pipeline`` Celery task
    5. Return immediately
    """
    # 0. Authenticate + load session
    try:
        authenticated_user = UserService(db).get_user_from_user_info(user_info)
        authenticated_uid = authenticated_user.id
    except Exception as exc:
        logger.error(f"❌ User verification failed: {exc}", exc_info=True)
        raise HTTPException(status_code=401, detail="User verification failed")

    session_data = await OrchestratorSessionManager.get_session(session_id)
    if not session_data:
        raise HTTPException(status_code=404, detail=f"Session {session_id} not found")

    # Ownership check
    session_user_id = session_data.get("user_id")
    if session_user_id is not None and int(session_user_id) != authenticated_uid:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to resume this session.",
        )

    # State check: only paused sessions can be resumed
    if session_data.get("state") != PipelineStateEnum.PAUSED.value:
        raise HTTPException(
            status_code=409,
            detail=f"Session is '{session_data.get('state')}', not paused. Cannot resume.",
        )

    # 1. Mark interrupt as resolved
    resolved = await human_loop_manager.resolve_interrupt(
        interrupt_id=body.interrupt_id,
        value=body.value,
    )
    if not resolved:
        raise HTTPException(
            status_code=409,
            detail=f"Interrupt {body.interrupt_id} is invalid, stale, or already resolved.",
        )

    # 2. Read session data for pipeline config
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
