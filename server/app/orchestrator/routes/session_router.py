"""
Orchestrator Tracking API
=========================

Clean API for tracking sessions, checkpoints, agents, and
human-in-the-loop (HITL) interrupt management.

Includes POST /orchestrator/run to trigger a full pipeline execution.
"""
import logging

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional

from ..services.session_service import OrchestratorService
from ..schemas import OrchestratorStatusResponse
from ..schemas.pipeline.models import PipelineConfig, PipelineStep
from ..engine.session_manager import OrchestratorSessionManager
from ..engine.checkpointer import get_checkpoint_status
from ..hitl import human_loop_manager, InterruptState
from app.workers.orchestrator_worker import run_pipeline, resume_pipeline

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"])


# ---------------------------------------------------------------------------
# All registered agents (in pipeline execution order)
# ---------------------------------------------------------------------------
ALL_AGENTS = [
    "intent_agent",
    "design_agent",
    "integration_agent",
    "content_agent",
    "seo_agent",
    "frontend_agent",
    "backend_agent",
    "review_agent",
    "deploy_agent",
    "audit_agent",
    "repair_agent",
]


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class RunPipelineRequest(BaseModel):
    """Request body for POST /orchestrator/run"""
    prompt: str = Field(..., description="User prompt describing what to build")
    project_uid: str = Field(..., description="Project UID to run the pipeline for")
    user_id: int = Field(..., description="User ID who triggered the run")
    agent_names: Optional[List[str]] = Field(
        default=None,
        description="Agents to run (defaults to ALL agents). Order matters.",
    )
    pipeline_name: str = Field(default="full_pipeline", description="Pipeline name")
    stop_on_failure: bool = Field(default=True, description="Stop pipeline if an agent fails")
    metadata: Optional[Dict[str, Any]] = Field(default=None, description="Extra metadata")


class RunPipelineResponse(BaseModel):
    """Response for POST /orchestrator/run"""
    session_id: str
    pipeline_name: str
    agents: List[str]
    status: str = "started"
    message: str


# ---------------------------------------------------------------------------
# POST /orchestrator/run — Trigger full pipeline
# ---------------------------------------------------------------------------

@router.post("/run", response_model=RunPipelineResponse)
async def trigger_pipeline(body: RunPipelineRequest):
    """
    Trigger the orchestrator pipeline via a **Celery task**.

    Flow::

        1. Create a Redis session (instant)
        2. Enqueue ``run_pipeline`` Celery task
        3. Return session_id immediately

    The actual execution happens in a separate Celery worker process.
    Track progress via:

    - ``GET /orchestrator/sessions/{session_id}``       → overall status
    - ``GET /orchestrator/sessions/{session_id}/agents`` → per-agent details

    **Example request:**

    .. code-block:: json

        {
            "prompt": "Build me a landing page for a SaaS product",
            "project_uid": "proj_abc123",
            "user_id": 1
        }

    **Example with specific agents:**

    .. code-block:: json

        {
            "prompt": "Only run intent + design",
            "project_uid": "proj_abc123",
            "user_id": 1,
            "agent_names": ["intent_agent", "design_agent"]
        }

    Returns:
        RunPipelineResponse with session_id and status.

    Raises:
        HTTPException 503: If the Celery broker (Redis) is unreachable.
    """
    # Decide which agents to run
    agents = body.agent_names or ALL_AGENTS

    logger.info(
        f"🚀 POST /orchestrator/run — prompt={body.prompt[:80]!r} "
        f"project={body.project_uid} user={body.user_id} agents={agents}"
    )

    # Create session in Redis
    session_id = await OrchestratorSessionManager.create_session(
        project_uid=body.project_uid,
        user_id=body.user_id,
        pipeline_name=body.pipeline_name,
        prompt=body.prompt,
        agent_names=agents,
        metadata=body.metadata,
    )

    # Enqueue the pipeline as a Celery task (executes in a separate worker)
    try:
        task = run_pipeline.delay(
            session_id=session_id,
            pipeline_name=body.pipeline_name,
            agent_names=agents,
            prompt=body.prompt,
            project_uid=body.project_uid,
            user_id=body.user_id,
            stop_on_failure=body.stop_on_failure,
            metadata=body.metadata,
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

    return RunPipelineResponse(
        session_id=session_id,
        pipeline_name=body.pipeline_name,
        agents=agents,
        status="started",
        message=f"Pipeline '{body.pipeline_name}' started with {len(agents)} agents. "
                f"Track progress at GET /orchestrator/sessions/{session_id}",
    )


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


# ---------------------------------------------------------------------------
# LangGraph Checkpoint Inspection (dual-layer: Redis L1 + PostgreSQL L2)
# ---------------------------------------------------------------------------

@router.get("/sessions/{session_id}/checkpoint")
async def get_langgraph_checkpoint(session_id: str) -> Dict[str, Any]:
    """
    Get the latest LangGraph checkpoint for a session.

    Returns the actual graph state snapshot stored by the dual-layer
    checkpointer (Redis for fast access, PostgreSQL for durability).

    This shows what LangGraph has persisted after each node execution,
    including channel keys, versions, and metadata.

    Returns::

        {
            "session_id": "orch_abc123",
            "checkpoint": {
                "thread_id": "orch_abc123",
                "checkpoint_id": "1ef...",
                "checkpoint_ts": "2026-03-02T...",
                "channel_keys": ["session_id", "agent_outputs", "errors", ...],
                "channel_versions": {...},
                "metadata": {"source": "loop", "step": 3, ...},
                "source": "redis",
                "has_parent": true
            }
        }
    """
    checkpoint = await OrchestratorService.get_langgraph_checkpoint(session_id)
    if checkpoint is None:
        raise HTTPException(
            status_code=404,
            detail=f"No LangGraph checkpoint found for session {session_id}",
        )
    return {
        "session_id": session_id,
        "checkpoint": checkpoint,
    }


@router.get("/sessions/{session_id}/checkpoint/history")
async def get_langgraph_checkpoint_history(
    session_id: str,
    limit: int = Query(20, ge=1, le=100, description="Max checkpoints to return"),
) -> Dict[str, Any]:
    """
    List LangGraph checkpoint history for a session (newest first).

    Uses PostgreSQL as the authoritative source since it has the
    complete checkpoint history (Redis may have evicted older entries).

    Returns::

        {
            "session_id": "orch_abc123",
            "checkpoints": [
                {
                    "checkpoint_id": "1ef...",
                    "checkpoint_ts": "2026-03-02T...",
                    "channel_keys": [...],
                    "metadata": {"source": "loop", "step": 3},
                    "has_parent": true
                },
                ...
            ],
            "count": 3
        }
    """
    history = await OrchestratorService.get_langgraph_checkpoint_history(
        session_id, limit=limit
    )
    return {
        "session_id": session_id,
        "checkpoints": history,
        "count": len(history),
    }


@router.get("/health")
async def health_check() -> Dict[str, Any]:
    """Health check for orchestrator API — includes checkpointer status."""
    checkpoint_info = await get_checkpoint_status()
    return {
        "status": "healthy",
        "service": "orchestrator",
        "checkpointer": checkpoint_info,
    }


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
async def resume_session(
    session_id: str,
    body: ResumeRequest,
) -> Dict[str, Any]:
    """
    Submit the user's response to a pending HITL interrupt via **Celery**.

    Flow::

        1. Mark the interrupt as resolved in Redis
        2. Read session data to rebuild the PipelineConfig
        3. Enqueue ``resume_pipeline`` Celery task
        4. Return immediately

    The actual graph resume (``Command(resume=value)``) executes in a
    Celery worker — which may be a different process than the one that
    ran the original pipeline.  State continuity is guaranteed by the
    LangGraph checkpointer.

    Request body::

        {
            "interrupt_id": "int_abc123def456",
            "value": true
        }

    Returns:
        Dict with ``resumed``, ``interrupt_id``, ``session_id``, ``message``.

    Raises:
        HTTPException 404: Session not found.
        HTTPException 503: Celery broker unreachable.
    """
    # 1. Mark interrupt as resolved in Redis (for tracking)
    await human_loop_manager.resolve_interrupt(
        interrupt_id=body.interrupt_id,
        value=body.value,
    )

    # 2. Get session info to rebuild the pipeline config
    session_data = await OrchestratorSessionManager.get_session(session_id)
    if not session_data:
        raise HTTPException(
            status_code=404,
            detail=f"Session {session_id} not found",
        )

    import json
    agent_names = json.loads(session_data.get("agent_names", "[]"))
    pipeline_name = session_data.get("pipeline_name", "full_pipeline")
    prompt = session_data.get("prompt", "")
    project_uid = session_data.get("project_uid", "")
    user_id = int(session_data.get("user_id", 0))

    # 3. Enqueue the resume as a Celery task
    try:
        task = resume_pipeline.delay(
            session_id=session_id,
            pipeline_name=pipeline_name,
            agent_names=agent_names,
            resume_value=body.value,
            prompt=prompt,
            project_uid=project_uid,
            user_id=user_id,
        )
        logger.info(
            f"✅ Resume enqueued: session={session_id} Celery task={task.id}"
        )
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

