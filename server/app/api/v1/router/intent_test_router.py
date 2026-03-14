"""
Lightweight test endpoint for the Intent Agent.

Bypasses auth and database to test the intent agent in isolation.
DO NOT use in production — no auth, no DB, no Redis required.
"""

import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.orchestrator.agents.intent_agent import IntentAgent
from app.orchestrator.agents.base_agent import AgentContext
from app.orchestrator.events.emitter import SSEEmitter
from app.utils.model_manager import ModelManager

router = APIRouter(prefix="/test", tags=["Test - Intent Agent"])


class IntentTestRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="User prompt to classify")
    session_id: Optional[str] = Field(default=None, description="Optional session ID")
    project_uid: Optional[str] = Field(default=None, description="Optional project UID")
    project_memory: Optional[Dict[str, Any]] = Field(default=None, description="Project memory for modification/bug_fix intents")


@router.post("/intent")
async def test_intent_agent(request: IntentTestRequest):
    """
    Test the intent agent directly — no auth, no DB, no Redis needed.
    Just sends the prompt to the LLM and returns the classification.
    """
    session_id = request.session_id or f"test-{uuid.uuid4().hex[:8]}"
    project_uid = request.project_uid or f"proj-test-{uuid.uuid4().hex[:8]}"

    # Build metadata with project_memory if provided
    metadata = {}
    if request.project_memory:
        metadata["project_memory"] = request.project_memory

    # Build a minimal AgentContext
    context = AgentContext(
        session_id=session_id,
        project_uid=project_uid,
        user_id=0,
        prompt=request.prompt,
        emitter=SSEEmitter(),
        model_manager=ModelManager(),
        metadata=metadata,
    )

    agent = IntentAgent()
    result = await agent.execute(context)

    return {
        "success": True,
        "session_id": session_id,
        "project_uid": project_uid,
        "result": result,
    }


@router.post("/plan")
async def test_plan_mode(request: IntentTestRequest):
    """
    Test the full plan mode flow: intent classification → GenericMessageHandler.

    If intent == "plan", calls the LLM to generate a conversational response.
    No auth, no DB, no Redis, no Celery needed.
    """
    from app.orchestrator.agents.utils.generic_message_handler import (
        generic_message_handler,
    )

    session_id = request.session_id or f"test-{uuid.uuid4().hex[:8]}"
    project_uid = request.project_uid or f"proj-test-{uuid.uuid4().hex[:8]}"

    metadata = {}
    if request.project_memory:
        metadata["project_memory"] = request.project_memory

    context = AgentContext(
        session_id=session_id,
        project_uid=project_uid,
        user_id=0,
        prompt=request.prompt,
        emitter=SSEEmitter(),
        model_manager=ModelManager(),
        metadata=metadata,
    )

    # Step 1: Intent classification
    agent = IntentAgent()
    intent_result = await agent.execute(context)

    intent = intent_result.get("intent")
    routing = intent_result.get("routing", {})
    should_continue = routing.get("should_continue", True)

    # Step 2: If plan mode, call GenericMessageHandler for LLM response
    plan_response = None
    if intent == "plan" and not should_continue:
        plan_response = generic_message_handler.get_generic_response(
            user_query=request.prompt,
        )

    return {
        "success": True,
        "session_id": session_id,
        "project_uid": project_uid,
        "intent_result": intent_result,
        "plan_response": plan_response,
    }
