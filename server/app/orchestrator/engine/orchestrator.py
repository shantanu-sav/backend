"""
Core Orchestrator Engine
========================

Executes a pipeline of agents using LangGraph for orchestration.

LangGraph manages the execution flow, state updates, and concurrent
agent execution. The orchestrator wraps LangGraph and provides:
    - Session management (Redis persistence)
    - SSE event emission
    - Progress tracking
    - Error aggregation

Concurrency:
    - 100+ users can run pipelines simultaneously — each pipeline is an
      independent asyncio task with its own session_id.
    - A global semaphore caps concurrent pipeline executions to prevent
      resource exhaustion (configurable via MAX_CONCURRENT_PIPELINES).
    - LangGraph handles parallel agent execution via StateGraph nodes

SSE events fire within 100ms of each state change (acceptance criterion).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional

from ..events.emitter import SSEEmitter, sse_emitter
from ..events.models import AgentEvent, EventType
from .agent_factory import AgentFactory, agent_factory
from .graph_builder import GraphBuilder
from ..schemas import (
    AgentResult,
    AgentStateEnum,
    PipelineConfig,
    PipelineResult,
    PipelineStateEnum,
)
from .session_manager import OrchestratorSessionManager, orchestrator_session_manager
from .state import PipelineState
from .checkpointer import get_checkpointer, close_checkpointer
from app.services.v1.job_service import JobService
from app.models.job import JobType, JobStatus
from app.models.database import get_db

# Trace ID support for request tracking
from ..utils.trace import (
    generate_trace_id,
    set_trace_context,
    get_trace_context,
    TraceContextLogger,
)

# Lazy import to avoid circular dependency at module level
_model_manager = None


def _get_model_manager():
    """Lazily import and cache the ModelManager singleton."""
    global _model_manager
    if _model_manager is None:
        from app.utils.model_manager import ModelManager
        _model_manager = ModelManager()
    return _model_manager

logger = TraceContextLogger(__name__)  # Auto-includes trace_id in all logs

# ---------------------------------------------------------------------------
# Concurrency control  (handles 100+ parallel users)
# ---------------------------------------------------------------------------
MAX_CONCURRENT_PIPELINES = 100
_pipeline_semaphore = asyncio.Semaphore(MAX_CONCURRENT_PIPELINES)


class Orchestrator:
    """
    The central execution engine powered by LangGraph.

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
        factory: AgentFactory | None = None,
        emitter: SSEEmitter | None = None,
        session_mgr: OrchestratorSessionManager | None = None,
    ) -> None:
        self._factory = factory or agent_factory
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
        project_id: int | None = None,
        trace_id: str | None = None,  # NEW: Accept optional trace_id
    ) -> PipelineResult:
        """
        Execute a pipeline end-to-end using LangGraph.

        Respects the global concurrency semaphore so 100+ users can run
        pipelines simultaneously without resource exhaustion.
        
        Args:
            session_id: Unique orchestrator session identifier
            pipeline: Pipeline configuration with agents to execute
            prompt: User's original prompt
            project_uid: Project being worked on
            user_id: User who initiated the pipeline
            metadata: Optional metadata dict
            project_id: Optional database project ID
            trace_id: Optional trace ID (generated if not provided)
        
        Returns:
            PipelineResult with execution status and outputs
        """
        # Generate trace ID if not provided
        if not trace_id:
            trace_id = generate_trace_id(prefix="orch")
        
        # Set trace context for this async execution
        set_trace_context(trace_id=trace_id, session_id=session_id)
        
        logger.info(
            f"Starting orchestration for pipeline '{pipeline.name}'",
            extra={
                "pipeline": pipeline.name,
                "user_id": user_id,
                "project_uid": project_uid,
            }
        )
        
        async with _pipeline_semaphore:
            return await self._run_inner(
                session_id, pipeline, prompt, project_uid, user_id, metadata, project_id, trace_id,
            )

    async def _run_inner(
        self,
        session_id: str,
        pipeline: PipelineConfig,
        prompt: str,
        project_uid: str,
        user_id: int,
        metadata: Dict[str, Any] | None = None,
        project_id: int | None = None,
        trace_id: str | None = None,
    ) -> PipelineResult:
        """Execute pipeline using LangGraph."""
        pipeline_state = PipelineState()
        pipeline_result = PipelineResult(
            session_id=session_id,
            trace_id=trace_id,
            pipeline_name=pipeline.name,
            state=PipelineStateEnum.CREATED,
        )

        all_names = pipeline.all_agent_names()
        
        # --- CREATE JOB RECORD IN DATABASE (dual tracking like context_worker) ---
        db = None
        job_id = None
        try:
            db = next(get_db())
            job = JobService.create_job(
                db=db,
                job_type=JobType.GENERATION,
                job_name=f"orchestrator_{pipeline.name}",
                description=f"Orchestrator pipeline: {pipeline.name}",
                user_id=user_id,
                workspace_id=None,  # Orchestrator jobs aren't workspace-scoped
                project_id=project_id,
                input_data={
                    "session_id": session_id,
                    "trace_id": trace_id,
                    "pipeline": pipeline.name,
                },
            )
            job_id = job.id
            logger.info(f"✅ Created job {job_id} for orchestrator", extra={"job_id": job_id})
        except Exception as e:
            logger.warning(f"⚠️  Failed to create job for orchestrator: {e}")
            # Continue without database tracking

        # Validate agents exist
        try:
            self._factory.resolve_pipeline(all_names)
        except ValueError as exc:
            pipeline_result.finalize(PipelineStateEnum.FAILED, error=str(exc))
            await self._emit_pipeline_failed(session_id, pipeline.name, str(exc))
            await self._session.finalize(session_id, PipelineStateEnum.FAILED, str(exc))
            
            # Fail job if created
            if job_id and db:
                try:
                    JobService.fail_job(db, job_id, str(exc))
                except Exception as e:
                    logger.warning(f"⚠️  Failed to mark job as failed: {e}")
            
            return pipeline_result

        # Build LangGraph
        try:
            # Get LangGraph PostgreSQL checkpointer for durable state
            checkpointer = await get_checkpointer()
            
            builder = GraphBuilder(
                factory=self._factory,
                emitter=self._emitter,
                session_mgr=self._session,
                model_manager=_get_model_manager(),
                db=db,
                job_id=job_id,
                checkpointer=checkpointer,
            )
            graph = builder.build(pipeline)
        except Exception as exc:
            error_msg = f"Failed to build graph: {exc}"
            logger.error(error_msg)
            pipeline_result.finalize(PipelineStateEnum.FAILED, error=error_msg)
            await self._emit_pipeline_failed(session_id, pipeline.name, error_msg)
            await self._session.finalize(session_id, PipelineStateEnum.FAILED, error_msg)
            
            # Fail job if created
            if job_id and db:
                try:
                    JobService.fail_job(db, job_id, error_msg)
                except Exception as e:
                    logger.warning(f"⚠️  Failed to mark job as failed: {e}")
            
            return pipeline_result

        # Initial state for LangGraph
        initial_state = {
            "session_id": session_id,
            "trace_id": trace_id,
            "project_uid": project_uid,
            "user_id": user_id,
            "prompt": prompt,
            "agent_outputs": {},
            "metadata": metadata or {},
            "errors": [],
            "current_agent": "",
        }

        # --- Pipeline started ---
        pipeline_state.transition(PipelineStateEnum.RUNNING)
        pipeline_result.state = PipelineStateEnum.RUNNING
        await self._session.set_running(session_id, all_names[0] if all_names else "")
        await self._emit_pipeline_started(session_id, pipeline.name, all_names)
        
        # Start job tracking
        if job_id and db:
            try:
                JobService.start_job(db, job_id)
                logger.info(f"▶️  Job {job_id} started")
            except Exception as e:
                logger.warning(f"⚠️  Failed to start job: {e}")

        # --- Execute via LangGraph ---
        try:
            # thread_id enables LangGraph checkpointer to persist/resume state
            lg_config = {"configurable": {"thread_id": session_id}}
            final_state = await graph.ainvoke(initial_state, config=lg_config)

            # ── Check if graph was interrupted (HITL pause) ──
            # When interrupt() is called in a node, ainvoke() returns the
            # partial state.  graph.aget_state().next is non-empty when the
            # graph still has pending nodes (i.e. it was interrupted).
            state_snapshot = await graph.aget_state(lg_config)
            if state_snapshot.next:
                # Graph is paused — waiting for user input
                paused_at = state_snapshot.next[0] if state_snapshot.next else ""
                logger.info(
                    f"Pipeline paused for HITL: session={session_id} "
                    f"paused_at={paused_at}"
                )
                pipeline_state.transition(PipelineStateEnum.PAUSED)
                pipeline_result.state = PipelineStateEnum.PAUSED
                await self._session.pause_session(session_id, paused_at)

                # Emit SSE so the client knows the pipeline is paused
                await self._emitter.emit(AgentEvent(
                    event_type=EventType.PIPELINE_STARTED,
                    session_id=session_id,
                    data={
                        "pipeline_name": pipeline.name,
                        "state": "paused",
                        "paused_at_agent": paused_at,
                    },
                ))

                # Do NOT finalize session or close emitter — pipeline will resume
                return pipeline_result

            # Extract results from final state
            agent_outputs = final_state.get("agent_outputs", {})
            errors = final_state.get("errors", [])
            
            # Build agent results from outputs
            for agent_name in all_names:
                output = agent_outputs.get(agent_name, {})
                # Check if this agent had an error
                agent_errors = [e for e in errors if e.startswith(f"{agent_name}:")]
                
                if agent_errors:
                    result = AgentResult(
                        agent_name=agent_name,
                        state=AgentStateEnum.FAILED,
                        output=output,
                        error=agent_errors[0],
                    )
                else:
                    result = AgentResult(
                        agent_name=agent_name,
                        state=AgentStateEnum.COMPLETED,
                        output=output,
                    )
                
                result.finalize(result.state, output=output, error=result.error)
                pipeline_result.agent_results.append(result)
                await self._session.append_agent_result(session_id, result)
            
            # Determine final state
            if errors and pipeline.stop_on_failure:
                final_state_enum = PipelineStateEnum.FAILED
            elif errors:
                final_state_enum = PipelineStateEnum.COMPLETED  # completed with errors
            else:
                final_state_enum = PipelineStateEnum.COMPLETED
            
            pipeline_state.transition(final_state_enum)
            pipeline_result.finalize(final_state_enum, error=errors[0] if errors else None)
            
        except Exception as exc:
            # Graph execution failed
            import traceback
            tb = traceback.format_exc()
            error_msg = f"Graph execution failed: {type(exc).__name__}: {exc}"
            logger.error(f"{error_msg}\n{tb}")
            
            pipeline_state.transition(PipelineStateEnum.FAILED)
            pipeline_result.finalize(PipelineStateEnum.FAILED, error=error_msg)
            final_state_enum = PipelineStateEnum.FAILED

        # --- Finalize ---
        await self._session.finalize(session_id, final_state_enum, pipeline_result.error)
        
        # --- FINALIZE JOB IN DATABASE (dual tracking like context_worker) ---
        if job_id and db:
            try:
                if final_state_enum == PipelineStateEnum.COMPLETED:
                    JobService.complete_job(
                        db=db,
                        job_id=job_id,
                        result={
                            "session_id": session_id,
                            "pipeline": pipeline.name,
                            "agents_completed": len(all_names)
                        }
                    )
                    logger.info(f"✅ Job {job_id} completed successfully")
                else:
                    JobService.fail_job(
                        db=db,
                        job_id=job_id,
                        error_message=pipeline_result.error or "Unknown error"
                    )
                    logger.info(f"❌ Job {job_id} marked as failed")
            except Exception as e:
                logger.warning(f"⚠️  Failed to finalize job {job_id}: {e}")

        if final_state_enum == PipelineStateEnum.COMPLETED:
            await self._emit_pipeline_completed(
                session_id, pipeline.name, pipeline_result.duration_ms
            )
        else:
            await self._emit_pipeline_failed(
                session_id, pipeline.name, pipeline_result.error or "Unknown error"
            )

        await self._emitter.close_session(session_id)

        logger.info(
            f"Pipeline '{pipeline.name}' finished: {final_state_enum.value} "
            f"({pipeline_result.duration_ms}ms) session={session_id}"
        )
        return pipeline_result

    # ------------------------------------------------------------------
    # Resume  (for HITL interrupt resolution via LangGraph Command)
    # ------------------------------------------------------------------

    async def resume(
        self,
        session_id: str,
        pipeline: PipelineConfig,
        resume_value: Any,
        prompt: str = "",
        project_uid: str = "",
        user_id: int = 0,
        metadata: Dict[str, Any] | None = None,
        project_id: int | None = None,
    ) -> PipelineResult:
        """
        Resume a pipeline that was paused by a LangGraph ``interrupt()``.

        Uses LangGraph's ``Command(resume=value)`` to feed the user's
        response back into the graph and continue execution from where
        it paused.

        Args:
            session_id:   The session_id used as thread_id for the checkpointer.
            pipeline:     The same PipelineConfig (needed to rebuild the graph).
            resume_value: The value to send back (e.g. True, "option_a", text).
            prompt:       Original prompt (for graph rebuild).
            project_uid:  Project UID.
            user_id:      User ID.
            metadata:     Optional metadata.
            project_id:   Optional DB project ID.

        Returns:
            PipelineResult with execution status after resumption.
        """
        from langgraph.types import Command

        trace_id = generate_trace_id(prefix="orch_resume")
        set_trace_context(trace_id=trace_id, session_id=session_id)
        logger.info(f"Resuming pipeline for session={session_id}")

        # Mark session as running again (was paused)
        await self._session.resume_session(session_id)

        async with _pipeline_semaphore:
            pipeline_result = PipelineResult(
                session_id=session_id,
                trace_id=trace_id,
                pipeline_name=pipeline.name,
            )

            try:
                checkpointer = await get_checkpointer()

                db = None
                try:
                    db = next(get_db())
                except Exception:
                    pass

                builder = GraphBuilder(
                    factory=self._factory,
                    emitter=self._emitter,
                    session_mgr=self._session,
                    model_manager=_get_model_manager(),
                    db=db,
                    job_id=None,
                    checkpointer=checkpointer,
                )
                graph = builder.build(pipeline)

                lg_config = {"configurable": {"thread_id": session_id}}

                # Resume the graph from the interrupt with user's value
                final_state = await graph.ainvoke(
                    Command(resume=resume_value),
                    config=lg_config,
                )

                # ── Check if another interrupt occurred during resume ──
                state_snapshot = await graph.aget_state(lg_config)
                if state_snapshot.next:
                    paused_at = state_snapshot.next[0] if state_snapshot.next else ""
                    logger.info(
                        f"Pipeline re-paused for HITL after resume: "
                        f"session={session_id} paused_at={paused_at}"
                    )
                    pipeline_result.state = PipelineStateEnum.PAUSED
                    await self._session.pause_session(session_id, paused_at)
                    return pipeline_result

                # Process results (same as normal run)
                agent_outputs = final_state.get("agent_outputs", {})
                errors = final_state.get("errors", [])
                all_names = pipeline.all_agent_names()

                for agent_name in all_names:
                    output = agent_outputs.get(agent_name, {})
                    agent_errors = [e for e in errors if e.startswith(f"{agent_name}:")]

                    if agent_errors:
                        result = AgentResult(
                            agent_name=agent_name,
                            state=AgentStateEnum.FAILED,
                            output=output,
                            error=agent_errors[0],
                        )
                    else:
                        result = AgentResult(
                            agent_name=agent_name,
                            state=AgentStateEnum.COMPLETED,
                            output=output,
                        )

                    result.finalize(result.state, output=output, error=result.error)
                    pipeline_result.agent_results.append(result)
                    await self._session.append_agent_result(session_id, result)

                if errors and pipeline.stop_on_failure:
                    final_state_enum = PipelineStateEnum.FAILED
                elif errors:
                    final_state_enum = PipelineStateEnum.COMPLETED
                else:
                    final_state_enum = PipelineStateEnum.COMPLETED

                pipeline_result.finalize(final_state_enum, error=errors[0] if errors else None)

            except Exception as exc:
                import traceback
                error_msg = f"Resume failed: {type(exc).__name__}: {exc}"
                logger.error(f"{error_msg}\n{traceback.format_exc()}")
                pipeline_result.finalize(PipelineStateEnum.FAILED, error=error_msg)
                final_state_enum = PipelineStateEnum.FAILED

            await self._session.finalize(session_id, final_state_enum, pipeline_result.error)

            if final_state_enum == PipelineStateEnum.COMPLETED:
                await self._emit_pipeline_completed(session_id, pipeline.name, pipeline_result.duration_ms)
            else:
                await self._emit_pipeline_failed(session_id, pipeline.name, pipeline_result.error or "Unknown")

            logger.info(
                f"Pipeline resumed: {final_state_enum.value} "
                f"({pipeline_result.duration_ms}ms) session={session_id}"
            )
            return pipeline_result

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    async def shutdown(self) -> None:
        """Close the LangGraph checkpointer connection pool."""
        await close_checkpointer()
        logger.info("Orchestrator shutdown complete")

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