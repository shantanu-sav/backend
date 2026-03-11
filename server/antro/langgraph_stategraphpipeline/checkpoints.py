"""TODO 1.3 — HITL Checkpoint Nodes.

Five checkpoint nodes sit between agent nodes at configurable edges.
Each is a conditional pass-through:
- If checkpoint is NOT enabled in HITLConfig → pass through (return {})
- If enabled → call interrupt() to pause the graph, return HITL state update on resume

The interrupt() call:
1. Sends the approval payload back to the Celery task caller
2. Persists full graph state to Redis via RedisSaver
3. Releases the worker
4. On resume: execution continues from the interrupt point with user response

Resume handling:
- approve         → return {} (continue to next node)
- request_changes → return Command(goto=<agent>) to re-run the agent
- restart         → return state with status=failed + restart flag

Note: ``interrupt`` and ``Command`` are imported from langgraph.types.
In environments without LangGraph installed, a stub is used.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from savannah.agents.base import hash_output
from savannah.models.hitl import ApprovalOption, ApprovalRequest, CheckpointID, TimeoutPolicy

logger = logging.getLogger("savannah.orchestrator.checkpoints")

# ---------------------------------------------------------------------------
# LangGraph imports with graceful fallback for testing
# ---------------------------------------------------------------------------

try:
    from langgraph.types import Command, interrupt
except ImportError:
    logger.warning("langgraph not installed — HITL checkpoints will use stubs")

    def interrupt(payload: Any) -> Any:  # type: ignore[misc]
        """Stub for environments without LangGraph."""
        raise RuntimeError("interrupt() called but langgraph is not installed")

    class Command:  # type: ignore[no-redef]
        """Stub for environments without LangGraph."""

        def __init__(self, **kwargs: Any):
            self.kwargs = kwargs


# ---------------------------------------------------------------------------
# Checkpoint → agent mapping (which agent does re-run target)
# ---------------------------------------------------------------------------

_CHECKPOINT_TO_AGENT: dict[str, str] = {
    CheckpointID.AFTER_INTENT: "intent",
    CheckpointID.AFTER_DESIGN: "architecture",
    CheckpointID.AFTER_FRONTEND: "frontend",
    CheckpointID.AFTER_TESTING: "testing",
    CheckpointID.BEFORE_DEPLOY: "deployment",
}


# ---------------------------------------------------------------------------
# Approval payload builders
# ---------------------------------------------------------------------------


def _build_review_data(checkpoint_id: str, state: dict) -> dict[str, Any]:
    """Build agent-specific review payload for the frontend."""
    if checkpoint_id == CheckpointID.AFTER_INTENT:
        intent = state.get("intent_output", {})
        data = intent.get("data", intent)
        return {
            "intent_type": data.get("intent_type"),
            "complexity": data.get("complexity"),
            "required_agents": data.get("required_agents", []),
            "parsed_requirements": data.get("parsed_requirements"),
        }

    if checkpoint_id == CheckpointID.AFTER_DESIGN:
        design = state.get("architecture_output", {})
        data = design.get("data", design)
        return {
            "theme": data.get("theme"),
            "typography": data.get("typography"),
            "layout": data.get("layout"),
            "components": data.get("components", []),
            "file_tree": data.get("file_tree"),
        }

    if checkpoint_id == CheckpointID.AFTER_FRONTEND:
        frontend = state.get("frontend_output", {})
        data = frontend.get("data", frontend)
        return {
            "files_created": frontend.get("files_created", []),
            "screenshot_url": data.get("screenshot_url"),
            "preview_url": data.get("preview_url"),
            "page_count": len(data.get("pages", [])),
        }

    if checkpoint_id == CheckpointID.AFTER_TESTING:
        testing = state.get("testing_output", {})
        data = testing.get("data", testing)
        return {
            "build_success": data.get("build_success"),
            "pass_count": data.get("pass_count", 0),
            "fail_count": data.get("fail_count", 0),
            "error_details": data.get("error_details", [])[:5],  # Limit for UI
            "page_screenshots": data.get("page_screenshots", {}),
        }

    if checkpoint_id == CheckpointID.BEFORE_DEPLOY:
        audit = state.get("audit_output", {})
        deployment = state.get("deployment_output", {})
        audit_data = audit.get("data", audit)
        deploy_data = deployment.get("data", deployment)
        return {
            "live_url": deploy_data.get("live_url"),
            "audit_scores": audit_data.get("scores", {}),
            "security_issues": audit_data.get("security_issues", []),
            "screenshot_url": deploy_data.get("screenshot_url"),
        }

    return {}


def _build_approval_options(
    checkpoint_id: str,
    hitl_state: dict,
    max_rounds: int,
) -> list[dict[str, Any]]:
    """Build available actions for this checkpoint."""
    current_round = hitl_state.get("round", 0)
    rounds_remaining = max(0, max_rounds - current_round)

    if rounds_remaining <= 0:
        # Max rounds exhausted — only approve or restart
        return [
            ApprovalOption(action="approve", label="Accept as-is").model_dump(),
            ApprovalOption(action="restart", label="Start over").model_dump(),
        ]

    return [
        ApprovalOption(action="approve", label="Looks good!").model_dump(),
        ApprovalOption(
            action="request_changes",
            label="Request changes",
            description=f"{rounds_remaining} revision(s) remaining",
            requires_feedback=True,
        ).model_dump(),
        ApprovalOption(action="restart", label="Start over").model_dump(),
    ]


# ---------------------------------------------------------------------------
# Handle resume response
# ---------------------------------------------------------------------------


def _handle_resume(
    user_response: dict[str, Any],
    checkpoint_id: str,
    state: dict,
) -> dict | Command:
    """Process the user's response after interrupt() resumes.

    Returns either:
    - dict: state update (for approve/restart)
    - Command(goto=agent): to re-run the agent (for request_changes)
    """
    action = user_response.get("action", "approve")
    feedback = user_response.get("feedback", "")

    # Update HITL state
    hitl_state = dict(state.get("hitl_state", {}))
    current_round = hitl_state.get("round", 0) + 1
    history = list(hitl_state.get("history", []))

    # Hash current output for diffing
    agent_name = _CHECKPOINT_TO_AGENT.get(checkpoint_id, "")
    output_channel = f"{agent_name}_output"
    current_output = state.get(output_channel, {})
    output_hash_val = hash_output(current_output.get("data", current_output))

    history.append({
        "round": current_round,
        "feedback": feedback or None,
        "output_hash": output_hash_val,
        "action": action,
    })

    hitl_state_update = {
        "checkpoint": checkpoint_id if action == "request_changes" else None,
        "round": current_round,
        "history": history,
    }

    if action == "approve":
        logger.info("HITL %s: approved (round %d)", checkpoint_id, current_round)
        return {
            "hitl_state": hitl_state_update,
            "status": state.get("_pre_pause_status", "generating"),
        }

    if action == "request_changes":
        logger.info("HITL %s: changes requested (round %d): %s", checkpoint_id, current_round, feedback[:100])
        # Use Command(goto=agent) to re-run the agent before this checkpoint
        target_agent = _CHECKPOINT_TO_AGENT.get(checkpoint_id)
        if target_agent:
            return Command(
                goto=target_agent,
                update={
                    "hitl_state": hitl_state_update,
                    "session_mode": "hitl_rerun",
                    "status": "resuming",
                },
            )
        # Fallback if no target agent
        return {"hitl_state": hitl_state_update, "status": "resuming"}

    if action == "restart":
        logger.info("HITL %s: restart requested", checkpoint_id)
        return {
            "hitl_state": hitl_state_update,
            "status": "failed",
            "_restart_requested": True,
        }

    logger.warning("HITL %s: unknown action '%s', treating as approve", checkpoint_id, action)
    return {"hitl_state": hitl_state_update}


# ---------------------------------------------------------------------------
# Checkpoint node factory
# ---------------------------------------------------------------------------


def _make_checkpoint_node(checkpoint_id: str):
    """Create a HITL checkpoint node function.

    If the checkpoint is enabled in HITLConfig:
    1. Build approval payload
    2. Call interrupt() — graph pauses, state saved to Redis
    3. On resume, process user response

    If not enabled: pass through (return empty dict).
    """

    def _checkpoint_node(state: dict) -> dict | Command:
        # Check if this checkpoint is enabled
        hitl_config = state.get("hitl_config", {})
        enabled = hitl_config.get("enabled_checkpoints", [])

        if checkpoint_id not in enabled:
            logger.debug("HITL %s: not enabled, passing through", checkpoint_id)
            return {}

        # Build approval request
        review_data = _build_review_data(checkpoint_id, state)
        max_rounds = hitl_config.get("max_feedback_rounds", 5)
        hitl_state = state.get("hitl_state", {})
        options = _build_approval_options(checkpoint_id, hitl_state, max_rounds)

        approval = ApprovalRequest(
            checkpoint=CheckpointID(checkpoint_id),
            review_data=review_data,
            options=[ApprovalOption(**o) for o in options],
            timeout_policy=TimeoutPolicy(hitl_config.get("timeout_policy", "auto_approve_30m")),
            feedback_rounds_remaining=max(0, max_rounds - hitl_state.get("round", 0)),
        )

        logger.info(
            "HITL %s: interrupting (round %d, %d remaining)",
            checkpoint_id,
            hitl_state.get("round", 0) + 1,
            approval.feedback_rounds_remaining,
        )

        # interrupt() pauses the graph — state auto-saved by RedisSaver
        # Returns with user_response when graph.invoke(Command(resume=...)) is called
        user_response = interrupt(approval.model_dump())

        # Process the user's response
        return _handle_resume(user_response, checkpoint_id, state)

    _checkpoint_node.__name__ = f"hitl_{checkpoint_id}"
    _checkpoint_node.__qualname__ = f"hitl_{checkpoint_id}"
    return _checkpoint_node


# ---------------------------------------------------------------------------
# Create all 5 checkpoint nodes
# ---------------------------------------------------------------------------

hitl_after_intent = _make_checkpoint_node(CheckpointID.AFTER_INTENT)
hitl_after_design = _make_checkpoint_node(CheckpointID.AFTER_DESIGN)
hitl_after_frontend = _make_checkpoint_node(CheckpointID.AFTER_FRONTEND)
hitl_after_testing = _make_checkpoint_node(CheckpointID.AFTER_TESTING)
hitl_before_deploy = _make_checkpoint_node(CheckpointID.BEFORE_DEPLOY)

ALL_CHECKPOINT_NODES = {
    "hitl_after_intent": hitl_after_intent,
    "hitl_after_design": hitl_after_design,
    "hitl_after_frontend": hitl_after_frontend,
    "hitl_after_testing": hitl_after_testing,
    "hitl_before_deploy": hitl_before_deploy,
}
