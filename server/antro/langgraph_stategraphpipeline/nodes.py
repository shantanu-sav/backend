"""TODO 1.2 — LangGraph Node Functions.

Each agent is wrapped as a LangGraph node function with signature:
    ``async def run_<agent>(state: PipelineState) -> dict``

Node functions handle:
1. SSE event emission (started)
2. Context assembly via ContextAssembler
3. Agent execution
4. Error routing on failure (abort/degrade/skip/request_input)
5. SSE event emission (completed/failed)
6. Return partial state update dict

These functions are added to the StateGraph as nodes in graph.py.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from savannah.models.output import AgentError, AgentStatus
from savannah.models.state import AGENT_OUTPUT_CHANNELS, PipelineStatus
from savannah.orchestrator.context import context_assembler
from savannah.orchestrator.errors import ErrorAction, error_router
from savannah.orchestrator.events import EventEmitter

logger = logging.getLogger("savannah.orchestrator.nodes")


# ---------------------------------------------------------------------------
# Agent registry — populated at startup by register_agent()
# ---------------------------------------------------------------------------

_agents: dict[str, Any] = {}  # agent_name → BaseAgent instance
_emitter: EventEmitter = EventEmitter()  # Replaced with Redis-backed emitter in production


def register_agent(name: str, agent: Any) -> None:
    """Register an agent instance for use by node functions."""
    _agents[name] = agent
    logger.info("Registered agent: %s (%s)", name, type(agent).__name__)


def set_emitter(emitter: EventEmitter) -> None:
    """Set the EventEmitter instance (call at startup with Redis client)."""
    global _emitter
    _emitter = emitter


# ---------------------------------------------------------------------------
# Phase / status mapping
# ---------------------------------------------------------------------------

_AGENT_PHASE: dict[str, str] = {
    "intent": "planning",
    "architecture": "planning",
    "seo": "generating",
    "content": "generating",
    "database": "generating",
    "frontend": "generating",
    "backend": "generating",
    "integration": "integrating",
    "testing": "validating",
    "repair": "validating",
    "deployment": "deploying",
    "audit": "validating",
}

_AGENT_STATUS: dict[str, str] = {
    "intent": PipelineStatus.PLANNING,
    "architecture": PipelineStatus.PLANNING,
    "seo": PipelineStatus.GENERATING,
    "content": PipelineStatus.GENERATING,
    "database": PipelineStatus.GENERATING,
    "frontend": PipelineStatus.GENERATING,
    "backend": PipelineStatus.GENERATING,
    "integration": PipelineStatus.INTEGRATING,
    "testing": PipelineStatus.VALIDATING,
    "repair": PipelineStatus.VALIDATING,
    "deployment": PipelineStatus.VALIDATING,
    "audit": PipelineStatus.VALIDATING,
}


# ---------------------------------------------------------------------------
# Generic node factory — creates a node function for any agent
# ---------------------------------------------------------------------------


def _make_node(agent_name: str):
    """Create a LangGraph node function for the given agent.

    Returns an async function with the correct signature for StateGraph.add_node().
    """

    async def _node(state: dict) -> dict:
        build_id = state.get("build_id", "unknown")
        output_channel = AGENT_OUTPUT_CHANNELS[agent_name]
        phase = _AGENT_PHASE.get(agent_name, "")
        status = _AGENT_STATUS.get(agent_name, PipelineStatus.GENERATING)

        # 1. Emit started event
        await _emitter.agent_started(build_id, agent_name, phase=phase)

        # 2. Get agent instance
        agent = _agents.get(agent_name)
        if agent is None:
            logger.error("Node %s: agent not registered", agent_name)
            error = AgentError(
                code="agent_not_registered",
                message=f"Agent '{agent_name}' not registered. Call register_agent() at startup.",
                recoverable=False,
            )
            await _emitter.agent_failed(build_id, agent_name, error.code, error.message, "abort")
            return {
                output_channel: {"agent_name": agent_name, "status": "failed", "data": {}, "errors": [error.model_dump()]},
                "status": PipelineStatus.FAILED,
                "errors": [{"agent": agent_name, "error": error.model_dump()}],
            }

        # 3. Assemble context
        envelope = context_assembler.assemble(agent_name, state)

        # 4. Execute agent
        output = await agent.execute(envelope)

        # 5. Handle result
        if output.is_failed:
            return await _handle_failure(agent_name, output, state, build_id, output_channel)

        # 6. Success or partial — emit completed, return state update
        await _emitter.agent_completed(
            build_id,
            agent_name,
            duration_ms=output.duration_ms,
            status=output.status.value,
            summary=_brief_summary(agent_name, output.data),
        )

        return {
            output_channel: output.model_dump(),
            "status": status,
            "current_phase": phase,
        }

    # Set function name for LangGraph debugging
    _node.__name__ = f"run_{agent_name}"
    _node.__qualname__ = f"run_{agent_name}"
    return _node


async def _handle_failure(
    agent_name: str,
    output: Any,
    state: dict,
    build_id: str,
    output_channel: str,
) -> dict:
    """Handle a failed agent execution via ErrorRouter."""
    error = output.errors[0] if output.errors else AgentError(code="unknown", message="Unknown error")
    action = error_router.handle(agent_name, error)

    if action == ErrorAction.ABORT:
        await _emitter.agent_failed(build_id, agent_name, error.code, error.message, "abort")
        return {
            output_channel: output.model_dump(),
            "status": PipelineStatus.FAILED,
            "errors": [{"agent": agent_name, "error": error.model_dump(), "action": "abort"}],
        }

    if action == ErrorAction.DEGRADE:
        degraded = error_router.build_degraded_output(agent_name, error)
        await _emitter.agent_completed(
            build_id, agent_name,
            duration_ms=output.duration_ms,
            status="partial",
            summary=f"Degraded: using defaults ({error.message})",
        )
        return {
            output_channel: degraded,
            "status": _AGENT_STATUS.get(agent_name, PipelineStatus.GENERATING),
            "current_phase": _AGENT_PHASE.get(agent_name, ""),
            "errors": [{"agent": agent_name, "error": error.model_dump(), "action": "degrade"}],
        }

    if action == ErrorAction.SKIP:
        await _emitter.agent_completed(
            build_id, agent_name,
            duration_ms=output.duration_ms,
            status="partial",
            summary=f"Skipped: {error.message}",
        )
        return {
            output_channel: {"agent_name": agent_name, "status": "skipped", "data": {}, "_skipped": True},
            "status": _AGENT_STATUS.get(agent_name, PipelineStatus.GENERATING),
            "current_phase": _AGENT_PHASE.get(agent_name, ""),
            "errors": [{"agent": agent_name, "error": error.model_dump(), "action": "skip"}],
        }

    if action == ErrorAction.REQUEST_INPUT:
        # This will be handled by the HITL checkpoint node via interrupt()
        # For now, mark as failed — the checkpoint node decides what to do
        await _emitter.agent_failed(build_id, agent_name, error.code, error.message, "request_input")
        return {
            output_channel: output.model_dump(),
            "status": PipelineStatus.PAUSED,
            "errors": [{"agent": agent_name, "error": error.model_dump(), "action": "request_input"}],
        }

    # REPAIR action — just return the failure, graph conditional edge handles routing
    await _emitter.agent_failed(build_id, agent_name, error.code, error.message, "repair")
    return {
        output_channel: output.model_dump(),
        "status": _AGENT_STATUS.get(agent_name, PipelineStatus.GENERATING),
        "errors": [{"agent": agent_name, "error": error.model_dump(), "action": "repair"}],
    }


def _brief_summary(agent_name: str, data: dict[str, Any]) -> str:
    """Generate a one-line human-readable summary of agent output."""
    if not data:
        return ""
    summaries: dict[str, Any] = {
        "intent": lambda d: f"Intent: {d.get('intent_type', '?')}, complexity: {d.get('complexity', '?')}",
        "architecture": lambda d: f"Architecture: {len(d.get('components', []))} components, {len(d.get('layout', {}).get('pages', d.get('layout', [])))} layouts",
        "seo": lambda d: f"SEO: {len(d.get('meta_tags', {}))} pages configured",
        "content": lambda d: f"Content: {len(d.get('pages', {}))} pages of copy",
        "database": lambda d: f"Database: {len(d.get('tables', []))} tables",
        "frontend": lambda d: "Frontend: code generated",
        "backend": lambda d: "Backend: API routes generated",
        "integration": lambda d: "Integrations wired",
        "testing": lambda d: f"Tests: {d.get('pass_count', 0)} pass, {d.get('fail_count', 0)} fail",
        "repair": lambda d: "Repair: fixes applied",
        "deployment": lambda d: f"Deployed: {d.get('live_url', 'pending')}",
        "audit": lambda d: "Audit: checks complete",
    }
    fn = summaries.get(agent_name)
    if fn:
        try:
            return fn(data)
        except Exception:
            pass
    return f"{agent_name}: completed"


# ---------------------------------------------------------------------------
# Create all 12 node functions
# ---------------------------------------------------------------------------

run_intent = _make_node("intent")
run_architecture = _make_node("architecture")
run_seo = _make_node("seo")
run_content = _make_node("content")
run_database = _make_node("database")
run_frontend = _make_node("frontend")
run_backend = _make_node("backend")
run_integration = _make_node("integration")
run_testing = _make_node("testing")
run_repair = _make_node("repair")
run_deployment = _make_node("deployment")
run_audit = _make_node("audit")

ALL_NODE_FUNCTIONS = {
    "intent": run_intent,
    "architecture": run_architecture,
    "seo": run_seo,
    "content": run_content,
    "database": run_database,
    "frontend": run_frontend,
    "backend": run_backend,
    "integration": run_integration,
    "testing": run_testing,
    "repair": run_repair,
    "deployment": run_deployment,
    "audit": run_audit,
}
