"""
Orchestrator Router — Phase 1 Wiring
=====================================

Endpoint: POST /orchestrator/classify

Full flow:
    1. Receives a user prompt (+ project/user context)
    2. Runs `orchestrator.run()` with a single-step `intent_agent` pipeline
    3. Reads the intent output from the pipeline result
    4. Calls `IntentRouter.route()` to decide the next pipeline
    5. Returns the intent classification + routing decision to the caller

The caller (frontend or downstream service) can then use the routing
decision to trigger phase 2 (running the downstream pipeline).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.security import verify_token
from app.orchestrator.engine.orchestrator import orchestrator
from app.orchestrator.engine.session_manager import OrchestratorSessionManager
from app.orchestrator.agents.intent_agent.route import intent_router
from app.orchestrator.schemas.orchestrator_schemas import (
    PipelineConfig,
    PipelineStep,
    PipelineStateEnum,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orchestrator", tags=["Orchestrator"])


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class ClassifyRequest(BaseModel):
    """Request body for the intent classification endpoint."""
    prompt: str = Field(..., min_length=1, max_length=5000, description="User prompt to classify")
    project_uid: str = Field(..., description="Project UID for context")
    project_memory: Optional[Dict[str, Any]] = Field(None, description="Previous project context")
    user_context: Optional[Dict[str, Any]] = Field(None, description="User profile/history")
    conversation_history: Optional[list] = Field(None, description="Recent conversation messages")
    memory_age_days: Optional[int] = Field(None, description="Age of the project memory in days")
    debug: bool = Field(False, description="Enable debug traces in output")


class ClassifyResponse(BaseModel):
    """Response from the intent classification + routing endpoint."""
    success: bool
    session_id: str = Field(..., description="Orchestrator session ID for this run")
    duration_ms: Optional[float] = Field(None, description="Pipeline duration in ms")

    # Intent Agent output
    intent_output: Dict[str, Any] = Field(default_factory=dict, description="Full IntentOutput or DiscussionOutput")

    # Routing decision from IntentRouter
    routing: Dict[str, Any] = Field(default_factory=dict, description="Routing decision (pipeline, agents, etc.)")

    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

@router.post("/classify", response_model=ClassifyResponse)
async def classify_intent(
    request: ClassifyRequest,
    user_info: dict = Depends(verify_token),
):
    """
    Phase 1: Run the Intent Agent via the Orchestrator and return the
    classification + routing decision.

    Flow:
        orchestrator.run(intent_agent) → intent_router.route() → response
    """
    user_id = user_info.get("user_id") or user_info.get("id") or 0

    # Build a unique session ID
    session_id = f"orch_{uuid.uuid4().hex[:16]}"

    # Single-step pipeline: just the intent agent
    pipeline = PipelineConfig(
        name="intent_classification",
        steps=[PipelineStep(agents=["intent_agent"])],
        stop_on_failure=True,
    )

    # Metadata forwarded to the intent agent via context
    metadata = {
        "project_memory": request.project_memory,
        "user_context": request.user_context,
        "conversation_history": request.conversation_history,
        "memory_age_days": request.memory_age_days,
        "debug_mode": request.debug,
    }

    logger.info(
        f"POST /orchestrator/classify | user={user_id} "
        f"project={request.project_uid} session={session_id}"
    )

    # ── Phase 1a: Run the orchestrator with intent_agent ──────────────
    try:
        pipeline_result = await orchestrator.run(
            session_id=session_id,
            pipeline=pipeline,
            prompt=request.prompt,
            project_uid=request.project_uid,
            user_id=user_id,
            metadata=metadata,
        )
    except Exception as exc:
        logger.error(f"Orchestrator run failed: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Intent classification failed: {exc}",
        )

    # ── Extract intent agent output ───────────────────────────────────
    intent_output: Dict[str, Any] = {}
    for agent_result in pipeline_result.agent_results:
        if agent_result.agent_name == "intent_agent" and agent_result.output:
            intent_output = agent_result.output
            break

    if pipeline_result.state != PipelineStateEnum.COMPLETED or not intent_output:
        error_msg = pipeline_result.error or "Intent agent produced no output"
        # Find the actual agent error if pipeline-level error is empty
        if not pipeline_result.error:
            for ar in pipeline_result.agent_results:
                if ar.error:
                    error_msg = ar.error
                    break

        logger.warning(f"Intent classification failed: {error_msg}")
        return ClassifyResponse(
            success=False,
            session_id=session_id,
            duration_ms=pipeline_result.duration_ms,
            intent_output=intent_output,
            routing={},
            error=error_msg,
        )

    # ── Phase 1b: Route the intent output ─────────────────────────────
    routing_decision = intent_router.route(intent_output)

    logger.info(
        f"Intent classified: intent={intent_output.get('intent')} "
        f"mode={intent_output.get('request_mode')} "
        f"route={routing_decision.get('pipeline_name')} "
        f"should_continue={routing_decision.get('should_continue')} "
        f"session={session_id}"
    )

    return ClassifyResponse(
        success=True,
        session_id=session_id,
        duration_ms=pipeline_result.duration_ms,
        intent_output=intent_output,
        routing=routing_decision,
    )
