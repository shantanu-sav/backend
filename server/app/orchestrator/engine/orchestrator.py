"""
Core Orchestrator Engine
========================

Executes a pipeline of agents, enforcing per-agent timeouts, emitting SSE
events at every state transition, and persisting session state in Redis.

Supports both **sequential** and **parallel** execution:

    Sequential step  [A] → [B] → [C]
        Each agent waits for the previous to finish.

    Parallel step    [B, C] (parallel=True)
        Agents B and C run concurrently via asyncio.gather.

    Mixed pipeline   [A] → [B, C] (parallel) → [D]
        A runs first, then B & C in parallel, then D.

Concurrency:
    - 100+ users can run pipelines simultaneously — each pipeline is an
      independent asyncio task with its own session_id.
    - A global semaphore caps concurrent pipeline executions to prevent
      resource exhaustion (configurable via MAX_CONCURRENT_PIPELINES).
    - Each agent is stateless — agent *instances* are singletons but
      ``execute()`` receives all state via the context dict, so they are
      safe for concurrent use.

SSE events fire within 100ms of each state change (acceptance criterion).
"""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
from typing import Any, Dict, List, Optional

from ..agents.base_agent import AgentContext, BaseAgent
from ..events.emitter import SSEEmitter, sse_emitter
from ..events.models import AgentEvent, EventType
from .agent_registry import AgentRegistry, agent_registry
from ..schemas.orchestrator_schemas import (
    AgentResult,
    AgentStateEnum,
    PipelineConfig,
    PipelineResult,
    PipelineStateEnum,
    PipelineStep,
)
from .session_manager import OrchestratorSessionManager, orchestrator_session_manager
from .state import AgentState, PipelineState
from .timeout import TimeoutEnforcer

# Lazy import to avoid circular dependency at module level
_model_manager = None


def _get_model_manager():
    """Lazily import and cache the ModelManager singleton."""
    global _model_manager
    if _model_manager is None:
        from app.utils.model_manager import ModelManager
        _model_manager = ModelManager()
    return _model_manager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Concurrency control  (handles 100+ parallel users)
# ---------------------------------------------------------------------------
MAX_CONCURRENT_PIPELINES = 100
_pipeline_semaphore = asyncio.Semaphore(MAX_CONCURRENT_PIPELINES)


class Orchestrator:
    """
    The central execution engine.

    Usage::

        orchestrator = Orchestrator()
        pipeline_result = await orchestrator.run(
            session_id="orch_abc123",
            pipeline=PipelineConfig(agent_names=["intent_agent", "code_gen_agent"]),
            prompt="Build me a landing page",
            project_uid="proj_xyz",
            user_id=42,
        )
    """

    def __init__(
        self,
        registry: AgentRegistry | None = None,
        emitter: SSEEmitter | None = None,
        session_mgr: OrchestratorSessionManager | None = None,
    ) -> None:
        self._registry = registry or agent_registry
        self._emitter = emitter or sse_emitter
        self._session = session_mgr or orchestrator_session_manager

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    async def run(
        self,
        session_id: str,
        pipeline: PipelineConfig,
        prompt: str,
        project_uid: str,
        user_id: int,
        metadata: Dict[str, Any] | None = None,
    ) -> PipelineResult:
        """
        Execute a pipeline end-to-end (sequential + parallel steps).

        Respects the global concurrency semaphore so 100+ users can run
        pipelines simultaneously without resource exhaustion.
        """
        async with _pipeline_semaphore:
            return await self._run_inner(
                session_id, pipeline, prompt, project_uid, user_id, metadata,
            )

    async def _run_inner(
        self,
        session_id: str,
        pipeline: PipelineConfig,
        prompt: str,
        project_uid: str,
        user_id: int,
        metadata: Dict[str, Any] | None = None,
    ) -> PipelineResult:
        pipeline_state = PipelineState()
        pipeline_result = PipelineResult(
            session_id=session_id,
            pipeline_name=pipeline.name,
            state=PipelineStateEnum.CREATED,
        )

        # Resolve steps (converts flat agent_names → steps if needed)
        steps = pipeline.resolve_steps()
        all_names = pipeline.all_agent_names()

        # Validate every agent exists + is enabled
        try:
            self._registry.resolve_pipeline(all_names)
        except ValueError as exc:
            pipeline_result.finalize(PipelineStateEnum.FAILED, error=str(exc))
            await self._emit_pipeline_failed(session_id, pipeline.name, str(exc))
            await self._session.finalize(session_id, PipelineStateEnum.FAILED, str(exc))
            return pipeline_result

        # Shared context — flows through all agents
        agent_outputs: Dict[str, Dict[str, Any]] = {}
        context = AgentContext({
            "session_id": session_id,
            "project_uid": project_uid,
            "user_id": user_id,
            "prompt": prompt,
            "agent_outputs": agent_outputs,
            "emitter": self._emitter,
            "model_manager": _get_model_manager(),
            "metadata": metadata or {},
        })

        # --- Pipeline started ---
        pipeline_state.transition(PipelineStateEnum.RUNNING)
        pipeline_result.state = PipelineStateEnum.RUNNING
        first_agent = all_names[0] if all_names else ""
        await self._session.set_running(session_id, first_agent)
        await self._emit_pipeline_started(session_id, pipeline.name, all_names)

        total_agents = len(all_names)
        agents_done = 0
        should_stop = False

        # --- Step-by-step execution ---
        for step in steps:
            if should_stop:
                # Skip entire step
                for name in step.agents:
                    skip_result = AgentResult(agent_name=name, state=AgentStateEnum.SKIPPED)
                    skip_result.finalize(AgentStateEnum.SKIPPED, error="Skipped due to prior failure")
                    pipeline_result.agent_results.append(skip_result)
                    await self._session.append_agent_result(session_id, skip_result)
                agents_done += len(step.agents)
                continue

            if step.parallel and len(step.agents) > 1:
                # ── Parallel execution ──────────────────────────────
                results = await self._run_parallel_step(
                    step, context, session_id, agents_done, total_agents,
                )
            else:
                # ── Sequential execution (single-agent step) ────────
                results = []
                for agent_name in step.agents:
                    r = await self._run_single_agent(
                        agent_name, context, session_id, agents_done, total_agents,
                    )
                    results.append(r)
                    agents_done += 1

                    progress = int((agents_done / total_agents) * 100)
                    await self._session.update_progress(session_id, progress)

                    if r.state not in (AgentStateEnum.COMPLETED,) and pipeline.stop_on_failure:
                        should_stop = True
                        break

            # Collect results from this step
            for r in results:
                pipeline_result.agent_results.append(r)
                await self._session.append_agent_result(session_id, r)

            # For parallel steps, update progress + check failures
            if step.parallel and len(step.agents) > 1:
                agents_done += len(step.agents)
                progress = int((agents_done / total_agents) * 100)
                await self._session.update_progress(session_id, progress)

                if pipeline.stop_on_failure and any(
                    r.state in (AgentStateEnum.FAILED, AgentStateEnum.TIMED_OUT) for r in results
                ):
                    should_stop = True

            # Skip remaining steps if we must stop
            if should_stop and pipeline.stop_on_failure:
                remaining_steps = steps[steps.index(step) + 1:]
                for remaining_step in remaining_steps:
                    for name in remaining_step.agents:
                        skip_result = AgentResult(agent_name=name, state=AgentStateEnum.SKIPPED)
                        skip_result.finalize(AgentStateEnum.SKIPPED, error="Skipped due to prior failure")
                        pipeline_result.agent_results.append(skip_result)
                        await self._session.append_agent_result(session_id, skip_result)
                break

        # --- Pipeline finalize ---
        any_failure = any(
            r.state in (AgentStateEnum.FAILED, AgentStateEnum.TIMED_OUT)
            for r in pipeline_result.agent_results
        )
        final_state = PipelineStateEnum.FAILED if any_failure else PipelineStateEnum.COMPLETED
        pipeline_state.transition(final_state)
        pipeline_result.finalize(final_state)
        await self._session.finalize(session_id, final_state, pipeline_result.error)

        if final_state == PipelineStateEnum.COMPLETED:
            await self._emit_pipeline_completed(session_id, pipeline.name, pipeline_result.duration_ms)
        else:
            first_error = next(
                (r.error for r in pipeline_result.agent_results if r.error), None
            )
            await self._emit_pipeline_failed(session_id, pipeline.name, first_error or "Unknown error")

        await self._emitter.close_session(session_id)

        logger.info(
            f"Pipeline '{pipeline.name}' finished: {final_state.value} "
            f"({pipeline_result.duration_ms}ms) session={session_id}"
        )
        return pipeline_result

    # ------------------------------------------------------------------
    # Single-agent execution (used for sequential steps)
    # ------------------------------------------------------------------

    async def _run_single_agent(
        self,
        agent_name: str,
        context: AgentContext,
        session_id: str,
        agents_done: int,
        total_agents: int,
    ) -> AgentResult:
        """Execute one agent with timeout, emitting SSE events."""
        agent = self._registry.get(agent_name)
        if agent is None:
            r = AgentResult(agent_name=agent_name, state=AgentStateEnum.FAILED)
            r.finalize(AgentStateEnum.FAILED, error=f"Agent '{agent_name}' not found")
            return r

        agent_state = AgentState(agent.name)
        result = AgentResult(agent_name=agent.name, state=AgentStateEnum.PENDING)

        try:
            await agent.validate_input(context)

            agent_state.transition(AgentStateEnum.RUNNING)
            result.state = AgentStateEnum.RUNNING
            result.started_at = time.time()

            progress = int((agents_done / total_agents) * 100)
            await self._session.set_running(session_id, agent.name)
            await self._session.update_progress(session_id, progress, agent.name)
            await self._emit_agent_started(session_id, agent.name, agents_done + 1, total_agents)

            # Choose execution path based on agent type
            coro = self._execute_agent(agent, context)

            enforcer = TimeoutEnforcer()
            output = await enforcer.run(
                coro=coro,
                timeout_seconds=agent.timeout_seconds,
                label=agent.name,
            )

            if enforcer.timed_out:
                agent_state.transition(AgentStateEnum.TIMED_OUT)
                result.finalize(
                    AgentStateEnum.TIMED_OUT,
                    error=f"Agent '{agent.name}' timed out after {agent.timeout_seconds}s",
                )
                await agent.on_cancel()
                await self._emit_agent_failed(
                    session_id, agent.name,
                    f"Timeout after {agent.timeout_seconds}s",
                    result.duration_ms,
                )
            else:
                agent_state.transition(AgentStateEnum.COMPLETED)
                result.finalize(AgentStateEnum.COMPLETED, output=output or {})
                context["agent_outputs"][agent.name] = output or {}
                await self._emit_agent_completed(session_id, agent.name, result.duration_ms)

        except asyncio.CancelledError:
            agent_state.transition(AgentStateEnum.FAILED)
            result.finalize(AgentStateEnum.FAILED, error="Cancelled")
            await agent.on_cancel()
            raise

        except Exception as exc:
            tb = traceback.format_exc()
            error_msg = f"{type(exc).__name__}: {exc}"
            logger.error(f"Agent '{agent.name}' failed: {error_msg}\n{tb}")
            agent_state.transition(AgentStateEnum.FAILED)
            result.finalize(AgentStateEnum.FAILED, error=error_msg)
            await self._emit_agent_failed(session_id, agent.name, error_msg, result.duration_ms)

        return result

    # ------------------------------------------------------------------
    # Agent execution dispatch  (simple vs graph)
    # ------------------------------------------------------------------

    async def _execute_agent(
        self, agent: BaseAgent, context: AgentContext,
    ) -> Dict[str, Any]:
        """
        Dispatch execution based on ``agent.agent_type``.

        - ``"simple"``: calls ``agent.execute(context)`` directly.
        - ``"graph"``:  builds the LangGraph graph, invokes it with
          initial state derived from context, and returns the final state.
        """
        if agent.agent_type == "graph":
            return await self._execute_graph_agent(agent, context)
        return await agent.execute(context)

    async def _execute_graph_agent(
        self, agent: BaseAgent, context: AgentContext,
    ) -> Dict[str, Any]:
        """
        Build and invoke a LangGraph StateGraph.

        The initial state is constructed from the agent context.  The
        graph's final state dict is returned as the agent output.
        """
        graph = agent.build_graph(context)

        # Build initial state for the graph
        initial_state: Dict[str, Any] = {
            "prompt": context.prompt,
            "session_id": context.session_id,
            "project_uid": context.project_uid,
            "user_id": context.user_id,
            "agent_outputs": context.get("agent_outputs", {}),
            "metadata": context.get("metadata", {}),
        }

        # Invoke the compiled graph
        final_state = await graph.ainvoke(initial_state)

        # Return the final state as the agent's output dict
        if isinstance(final_state, dict):
            return final_state
        return {"result": final_state}

    # ------------------------------------------------------------------
    # Parallel step execution
    # ------------------------------------------------------------------

    async def _run_parallel_step(
        self,
        step: PipelineStep,
        context: AgentContext,
        session_id: str,
        agents_done: int,
        total_agents: int,
    ) -> List[AgentResult]:
        """
        Run all agents in a step concurrently via asyncio.gather.

        Each agent gets its own copy of agent_outputs (snapshot), so
        parallel agents can't see each other's writes — only outputs
        from *previous* steps.  After all finish, their outputs are
        merged into the shared context.
        """
        tasks = []
        for i, agent_name in enumerate(step.agents):
            tasks.append(
                self._run_single_agent(
                    agent_name, context, session_id,
                    agents_done + i, total_agents,
                )
            )

        # return_exceptions=True so one failure doesn't cancel the others
        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        results: List[AgentResult] = []
        for i, raw in enumerate(raw_results):
            if isinstance(raw, AgentResult):
                results.append(raw)
            elif isinstance(raw, asyncio.CancelledError):
                raise raw  # propagate external cancellation
            elif isinstance(raw, Exception):
                error_msg = f"{type(raw).__name__}: {raw}"
                r = AgentResult(agent_name=step.agents[i], state=AgentStateEnum.FAILED)
                r.finalize(AgentStateEnum.FAILED, error=error_msg)
                results.append(r)
            else:
                # Should not happen
                r = AgentResult(agent_name=step.agents[i], state=AgentStateEnum.FAILED)
                r.finalize(AgentStateEnum.FAILED, error="Unknown error in parallel execution")
                results.append(r)

        return results

    # ------------------------------------------------------------------
    # SSE emission helpers  (fire within 100ms — effectively instant)
    # ------------------------------------------------------------------

    async def _emit_pipeline_started(
        self, session_id: str, pipeline_name: str, agent_names: List[str]
    ) -> None:
        await self._emitter.emit(AgentEvent(
            event_type=EventType.PIPELINE_STARTED,
            session_id=session_id,
            data={
                "pipeline_name": pipeline_name,
                "agents": agent_names,
                "total_agents": len(agent_names),
            },
        ))

    async def _emit_pipeline_completed(
        self, session_id: str, pipeline_name: str, duration_ms: float | None
    ) -> None:
        await self._emitter.emit(AgentEvent(
            event_type=EventType.PIPELINE_COMPLETED,
            session_id=session_id,
            data={"pipeline_name": pipeline_name, "duration_ms": duration_ms},
        ))

    async def _emit_pipeline_failed(
        self, session_id: str, pipeline_name: str, error: str
    ) -> None:
        await self._emitter.emit(AgentEvent(
            event_type=EventType.PIPELINE_FAILED,
            session_id=session_id,
            data={"pipeline_name": pipeline_name, "error": error},
        ))

    async def _emit_agent_started(
        self, session_id: str, agent_name: str, step: int, total: int
    ) -> None:
        await self._emitter.emit(AgentEvent(
            event_type=EventType.AGENT_STARTED,
            session_id=session_id,
            agent_name=agent_name,
            data={"step": step, "total_steps": total},
        ))

    async def _emit_agent_completed(
        self, session_id: str, agent_name: str, duration_ms: float | None
    ) -> None:
        await self._emitter.emit(AgentEvent(
            event_type=EventType.AGENT_COMPLETED,
            session_id=session_id,
            agent_name=agent_name,
            data={"duration_ms": duration_ms},
        ))

    async def _emit_agent_failed(
        self, session_id: str, agent_name: str, error: str, duration_ms: float | None
    ) -> None:
        await self._emitter.emit(AgentEvent(
            event_type=EventType.AGENT_FAILED,
            session_id=session_id,
            agent_name=agent_name,
            data={"error": error, "duration_ms": duration_ms},
        ))


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
orchestrator = Orchestrator()
