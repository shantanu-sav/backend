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
                job_type=JobType.GENERATION,  # Using GENERATION type for orchestrator
                job_name=f"orchestrator_{pipeline.name}",
                description=f"Orchestrator pipeline: {pipeline.name}",
                user_id=user_id,
                project_id=project_id,
                metadata={
                    "session_id": session_id,
                    "trace_id": trace_id,
                    "pipeline": pipeline.name
                }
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
            builder = GraphBuilder(
                factory=self._factory,
                emitter=self._emitter,
                session_mgr=self._session,
                model_manager=_get_model_manager(),
                db=db,
                job_id=job_id,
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
            final_state = await graph.ainvoke(initial_state)
            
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