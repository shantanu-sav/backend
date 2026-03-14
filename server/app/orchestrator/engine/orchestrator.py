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
    - Each orchestration runs as an independent Celery task (1 worker = 1 pipeline).
    - Concurrency is controlled at the Celery worker pool level (--concurrency=N),
      NOT via in-process semaphores.
    - LangGraph handles parallel agent execution via StateGraph nodes.
    - During HITL pauses, the Celery worker is released. A new worker picks
      up the resume task from the queue.

SSE events fire within 100ms of each state change (acceptance criterion).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from langgraph.errors import GraphInterrupt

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

# Intent classification (runs BEFORE graph is built)
from ..utils.intent_classifier import intent_classifier as _intent_classifier, PIPELINE_AGENTS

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
        trace_id: str | None = None,
    ) -> PipelineResult:
        """
        Execute a pipeline end-to-end using LangGraph.

        Concurrency is managed at the Celery worker pool level — each
        pipeline runs in its own worker. No in-process semaphore needed.
        
        Args:
            session_id: Unique orchestrator session identifier
            pipeline: Pipeline configuration with agents to execute
            prompt: User's original prompt
            project_uid: Project being worked on
            user_id: User who initiated the pipeline
            metadata: Optional metadata dict
            trace_id: Optional trace ID (generated if not provided)
        
        Returns:
            PipelineResult with execution status and outputs
        """
        # Generate trace ID if not provided
        if not trace_id:
            trace_id = generate_trace_id(prefix="trc")
        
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
        
        return await self._run_inner(
            session_id, pipeline, prompt, project_uid, user_id, metadata, trace_id,
        )

    async def _run_inner(
        self,
        session_id: str,
        pipeline: PipelineConfig,
        prompt: str,
        project_uid: str,
        user_id: int,
        metadata: Dict[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> PipelineResult:
        """Execute pipeline using LangGraph."""
        pipeline_state = PipelineState()
        pipeline_result = PipelineResult(
            session_id=session_id,
            trace_id=trace_id,
            pipeline_name=pipeline.name,
            state=PipelineStateEnum.INIT,
        )

        agent_names = pipeline.all_agent_names()
        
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
                input_data={
                    "session_id": session_id,
                    "trace_id": trace_id,
                    "pipeline": pipeline.name,
                },
            )
            job_id = job.id
            logger.info(f"✅ Created job {job_id} for orchestrator", extra={"job_id": job_id})
        except Exception as e:
            logger.error(f"⚠️  Failed to create job for orchestrator: {e}")
            # Continue without database tracking

        # ── Run Intent Classification (before graph build) ────────
        intent_output = None
        try:
            await self._emitter.emit(AgentEvent(
                event_type=EventType.INTENT_STARTED,
                session_id=session_id,
                data={"message": "Classifying intent…"},
            ))

            intent_result = await _intent_classifier.intent_route(
                prompt=prompt,
                session_id=session_id,
                project_uid=project_uid,
                user_id=user_id,
                metadata=metadata,
            )
            intent_output = intent_result.intent_output

            await self._emitter.emit(AgentEvent(
                event_type=EventType.INTENT_COMPLETED,
                session_id=session_id,
                data={
                    "pipeline_name": intent_result.pipeline_name,
                    "agent_names": intent_result.agent_names,
                    "should_continue": intent_result.should_continue,
                },
            ))

            if not intent_result.should_continue:
                # Non-build mode or dead end — no pipeline to run
                logger.info(
                    f"Intent classifier halted pipeline: {intent_result.reason}"
                )
                pipeline_result.finalize(
                    PipelineStateEnum.DONE,
                    error=None,
                )
                # Store intent output so the caller can inspect it
                pipeline_result.agent_results.append(
                    AgentResult(
                        agent_name="intent_classifier",
                        trace_id=trace_id,
                        state=AgentStateEnum.COMPLETED,
                        output=intent_output,
                    )
                )
                await self._session.finalize(session_id, PipelineStateEnum.DONE)
                await self._emitter.close_session(session_id)
                return pipeline_result

            # Override pipeline config with intent-resolved routing.
            # Use the agent list from _resolve_pipeline() which dynamically
            # adds/removes research_agent based on should_call.
            if intent_result.pipeline_name:
                resolved_agents = intent_result.agent_names
                if not resolved_agents:
                    # Fallback to static PIPELINE_MAP if agent_names is empty
                    resolved_agents = PIPELINE_AGENTS.get(intent_result.pipeline_name)

                if resolved_agents:
                    pipeline = PipelineConfig(
                        name=intent_result.pipeline_name,
                        agent_names=resolved_agents,
                        stop_on_failure=intent_result.stop_on_failure,
                        metadata=pipeline.metadata if hasattr(pipeline, 'metadata') else {},
                    )
                    agent_names = pipeline.all_agent_names()
                    logger.info(f"Intent resolved pipeline='{pipeline.name}' agents={agent_names}")

                    # Persist the resolved pipeline + agents in the session
                    # so resume_pipeline rebuilds the exact same graph.
                    await self._session._update(session_id, {
                        "pipeline_name": intent_result.pipeline_name,
                        "agent_names": json.dumps(agent_names),
                    })

        except Exception as exc:
            logger.warning(
                f"Intent classification failed, proceeding with original pipeline: {exc}"
            )
            # Non-fatal — fall through with the original pipeline

        # Validate agents exist
        try:
            self._factory.validate_agents(agent_names)
        except ValueError as exc:
            pipeline_result.finalize(PipelineStateEnum.FAILED, error=str(exc))
            await self._emit_pipeline_failed(session_id, pipeline.name, str(exc))
            await self._session.finalize(session_id, PipelineStateEnum.FAILED, str(exc))
            await self._emitter.close_session(session_id)
            
            # Fail job if created
            if job_id and db:
                try:
                    JobService.fail_job(db, job_id, str(exc))
                except Exception as e:
                    logger.warning(f"⚠️  Failed to mark job as failed: {e}")
            
            return pipeline_result

        # Build LangGraph
        try:
            # Get dual-layer checkpointer (Redis L1 + PostgreSQL L2)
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
            await self._emitter.close_session(session_id)
            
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

        # Inject intent output so downstream agents can read it
        if intent_output:
            initial_state["intent"] = intent_output
            initial_state["agent_outputs"]["intent_agent"] = intent_output

        # --- Reset circuit breakers so stale OPEN states don't poison new runs ---
        from ..config.circuit_breaker import get_circuit_breaker_manager
        get_circuit_breaker_manager().reset_all()

        # --- Pipeline started ---
        pipeline_state.transition(PipelineStateEnum.PLANNING)
        pipeline_result.state = PipelineStateEnum.PLANNING
        await self._session.set_running(session_id, agent_names[0] if agent_names else "")
        await self._emit_pipeline_started(session_id, pipeline.name, agent_names)
        
        # Start job tracking
        if job_id and db:
            try:
                JobService.start_job(db, job_id)
                logger.info(f"▶️  Job {job_id} started")
            except Exception as e:
                logger.warning(f"⚠️  Failed to start job: {e}")

        # --- Execute via LangGraph ---
        try:
            # Unique thread_id per new run so old checkpoint errors don't
            # merge into the new state via the operator.add reducer.
            # Store it in the session so resume() can use the same one.
            lg_thread_id = f"{session_id}_{trace_id}"
            await self._session._update(session_id, {"lg_thread_id": lg_thread_id})
            lg_config = {"configurable": {"thread_id": lg_thread_id}}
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
                paused_event = AgentEvent(
                    event_type=EventType.PIPELINE_PAUSED,
                    session_id=session_id,
                    agent_name=paused_at,
                    data={
                        "pipeline_name": pipeline.name,
                        "paused_at_agent": paused_at,
                        "message": f"Pipeline paused — waiting for user input at '{paused_at}'",
                    },
                )
                await self._emitter.emit(paused_event)

                # Save the Stream ID of pipeline_paused so resume SSE
                # can replay from this point (no duplicate old events).
                if paused_event.event_id:
                    await self._session._update(session_id, {
                        "paused_event_id": str(paused_event.event_id),
                    })

                # Do NOT finalize session or close emitter — pipeline will resume
                return pipeline_result

            # Extract results from final state
            agent_outputs = final_state.get("agent_outputs", {})
            errors = final_state.get("errors", [])

            # ── Plan mode: conversational response (no pipeline) ──────
            intent_output = agent_outputs.get("intent_agent", {})
            routing = intent_output.get("routing", {})
            if (
                intent_output.get("intent") == "plan"
                and not routing.get("should_continue", True)
            ):
                await self._handle_plan_mode(
                    session_id=session_id,
                    prompt=prompt,
                    project_uid=project_uid,
                    user_id=user_id,
                    db=db,
                    job_id=job_id,
                    pipeline=pipeline,
                    pipeline_result=pipeline_result,
                    pipeline_state=pipeline_state,
                    agent_names=agent_names,
                    agent_outputs=agent_outputs,
                    trace_id=trace_id,
                )
                return pipeline_result
            
            # Build agent results from outputs
            for agent_name in agent_names:
                output = agent_outputs.get(agent_name, {})
                # Check if this agent had an error
                agent_errors = [e for e in errors if e.startswith(f"{agent_name}:")]
                
                if agent_errors:
                    result = AgentResult(
                        agent_name=agent_name,
                        trace_id=trace_id,
                        state=AgentStateEnum.FAILED,
                        output=output,
                        error=agent_errors[0],
                        has_checkpoint=True,  # LangGraph auto-checkpoints after each node
                    )
                else:
                    result = AgentResult(
                        agent_name=agent_name,
                        trace_id=trace_id,
                        state=AgentStateEnum.COMPLETED,
                        output=output,
                        has_checkpoint=True,  # LangGraph auto-checkpoints after each node
                    )
                
                result.finalize(result.state, output=output, error=result.error)
                pipeline_result.agent_results.append(result)
                await self._session.append_agent_result(session_id, result)
            
            # Determine final state
            if errors and pipeline.stop_on_failure:
                final_state_enum = PipelineStateEnum.FAILED
            elif errors:
                final_state_enum = PipelineStateEnum.DONE  # done with errors
            else:
                final_state_enum = PipelineStateEnum.DONE
            
            pipeline_state.transition(final_state_enum)
            pipeline_result.finalize(final_state_enum, error=errors[0] if errors else None)

        except GraphInterrupt:
            # ── LangGraph interrupt() raises GraphInterrupt ──
            # This is NOT an error — it means an agent requested HITL input.
            # Checkpoint is already saved. Mark as PAUSED and return so the
            # Celery worker finishes successfully (no retry).
            logger.info(
                f"GraphInterrupt caught: pipeline paused for HITL "
                f"session={session_id}"
            )
            state_snapshot = await graph.aget_state(lg_config)
            paused_at = state_snapshot.next[0] if state_snapshot.next else "unknown"

            pipeline_state.transition(PipelineStateEnum.PAUSED)
            pipeline_result.state = PipelineStateEnum.PAUSED
            await self._session.pause_session(session_id, paused_at)

            paused_event = AgentEvent(
                event_type=EventType.PIPELINE_PAUSED,
                session_id=session_id,
                agent_name=paused_at,
                data={
                    "pipeline_name": pipeline.name,
                    "paused_at_agent": paused_at,
                    "message": f"Pipeline paused — waiting for user input at '{paused_at}'",
                },
            )
            await self._emitter.emit(paused_event)

            if paused_event.event_id:
                await self._session._update(session_id, {
                    "paused_event_id": str(paused_event.event_id),
                })

            return pipeline_result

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
                if final_state_enum == PipelineStateEnum.DONE:
                    JobService.complete_job(
                        db=db,
                        job_id=job_id,
                        output_data={
                            "session_id": session_id,
                            "pipeline": pipeline.name,
                            "agents_completed": len(agent_names)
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

        if final_state_enum == PipelineStateEnum.DONE:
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
        trace_id: str | None = None,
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

        Returns:
            PipelineResult with execution status after resumption.
        """
        from langgraph.types import Command

        # Use trace_id from middleware/worker; fallback for direct calls.
        if not trace_id:
            trace_id = generate_trace_id(prefix="trc_resume")
        set_trace_context(trace_id=trace_id, session_id=session_id)
        logger.info(f"Resuming pipeline for session={session_id}")

        # Mark session as running again (was paused)
        await self._session.resume_session(session_id)

        pipeline_result = PipelineResult(
            session_id=session_id,
            trace_id=trace_id,
            pipeline_name=pipeline.name or "resume",
            state=PipelineStateEnum.INIT,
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

            logger.info(
                f"Resume: pipeline='{pipeline.name}' "
                f"agents={pipeline.all_agent_names()}"
            )

            # Read back the same thread_id used by the original run
            session_data = await self._session.get_session(session_id)
            lg_thread_id = (session_data or {}).get("lg_thread_id", session_id)
            lg_config = {"configurable": {"thread_id": lg_thread_id}}

            logger.info(
                f"Resume: thread_id={lg_thread_id} "
                f"resume_value_type={type(resume_value).__name__}"
            )

            # Verify the checkpoint exists and the graph is actually paused
            state_snapshot = await graph.aget_state(lg_config)
            if not state_snapshot or not state_snapshot.next:
                logger.error(
                    f"Resume failed: no pending interrupt found for "
                    f"thread_id={lg_thread_id}. "
                    f"snapshot.next={getattr(state_snapshot, 'next', None)}"
                )
                pipeline_result.state = PipelineStateEnum.FAILED
                pipeline_result.error = (
                    "No pending interrupt — the checkpoint may have expired "
                    "or the thread_id is wrong."
                )
                return pipeline_result

            logger.info(
                f"Resume: checkpoint found, paused at {state_snapshot.next}. "
                f"Resuming with Command(resume=...)."
            )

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

                # Emit SSE so the client knows the pipeline is paused again
                await self._emitter.emit(AgentEvent(
                    event_type=EventType.PIPELINE_PAUSED,
                    session_id=session_id,
                    agent_name=paused_at,
                    data={
                        "pipeline_name": pipeline.name or "resume",
                        "paused_at_agent": paused_at,
                        "message": f"Pipeline paused — waiting for user input at '{paused_at}'",
                    },
                ))

                return pipeline_result

            # Process results (same as normal run)
            agent_outputs = final_state.get("agent_outputs", {})
            errors = final_state.get("errors", [])
            agent_names = pipeline.all_agent_names()

            for agent_name in agent_names:
                output = agent_outputs.get(agent_name, {})
                agent_errors = [e for e in errors if e.startswith(f"{agent_name}:")]

                if agent_errors:
                    result = AgentResult(
                        agent_name=agent_name,
                        trace_id=trace_id,
                        state=AgentStateEnum.FAILED,
                        output=output,
                        error=agent_errors[0],
                        has_checkpoint=True,
                    )
                else:
                    result = AgentResult(
                        agent_name=agent_name,
                        trace_id=trace_id,
                        state=AgentStateEnum.COMPLETED,
                        output=output,
                        has_checkpoint=True,
                    )

                result.finalize(result.state, output=output, error=result.error)
                pipeline_result.agent_results.append(result)
                await self._session.append_agent_result(session_id, result)

            if errors and pipeline.stop_on_failure:
                final_state_enum = PipelineStateEnum.FAILED
            elif errors:
                final_state_enum = PipelineStateEnum.DONE
            else:
                final_state_enum = PipelineStateEnum.DONE

            pipeline_result.finalize(final_state_enum, error=errors[0] if errors else None)

        except GraphInterrupt:
            # ── Another interrupt during resume ──
            logger.info(
                f"GraphInterrupt caught during resume: pipeline re-paused "
                f"session={session_id}"
            )
            state_snapshot = await graph.aget_state(lg_config)
            paused_at = state_snapshot.next[0] if state_snapshot.next else "unknown"

            pipeline_result.state = PipelineStateEnum.PAUSED
            await self._session.pause_session(session_id, paused_at)

            await self._emitter.emit(AgentEvent(
                event_type=EventType.PIPELINE_PAUSED,
                session_id=session_id,
                agent_name=paused_at,
                data={
                    "pipeline_name": pipeline.name or "resume",
                    "paused_at_agent": paused_at,
                    "message": f"Pipeline paused — waiting for user input at '{paused_at}'",
                },
            ))
            return pipeline_result

        except Exception as exc:
            import traceback
            error_msg = f"Resume failed: {type(exc).__name__}: {exc}"
            logger.error(f"{error_msg}\n{traceback.format_exc()}")
            pipeline_result.finalize(PipelineStateEnum.FAILED, error=error_msg)
            final_state_enum = PipelineStateEnum.FAILED

        await self._session.finalize(session_id, final_state_enum, pipeline_result.error)

        if final_state_enum == PipelineStateEnum.DONE:
            await self._emit_pipeline_completed(session_id, pipeline.name, pipeline_result.duration_ms)
        else:
            await self._emit_pipeline_failed(session_id, pipeline.name, pipeline_result.error or "Unknown")

        await self._emitter.close_session(session_id)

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
    # Plan mode — conversational LLM response (no pipeline)
    # ------------------------------------------------------------------

    async def _handle_plan_mode(
        self,
        session_id: str,
        prompt: str,
        project_uid: str,
        user_id: int,
        db,
        job_id: int | None,
        pipeline: PipelineConfig,
        pipeline_result: PipelineResult,
        pipeline_state: PipelineState,
        agent_names: List[str],
        agent_outputs: Dict[str, Any],
        trace_id: str | None,
    ) -> None:
        """
        Handle plan/conversational intent: call GenericMessageHandler,
        emit the response as an SSE event, and persist to chat history
        + conversation memory.

        Mutates *pipeline_result* and *pipeline_state* in place.
        """
        from app.orchestrator.agents.utils.generic_message_handler import (
            generic_message_handler,
        )

        logger.info(
            f"Plan mode detected — generating conversational response "
            f"(session={session_id})"
        )

        # ── 1. Call LLM via GenericMessageHandler ─────────────────────
        try:
            handler_result = await asyncio.to_thread(
                generic_message_handler.get_generic_response,
                user_query=prompt,
            )
            llm_response = handler_result.get("response", "")
            success = handler_result.get("success", False)
        except Exception as exc:
            logger.error(f"GenericMessageHandler failed: {exc}", exc_info=True)
            llm_response = (
                "I'm having trouble responding right now. "
                "Could you try again in a moment?"
            )
            success = False

        # ── 2. Emit SSE generic_response event ───────────────────────
        message_id = f"aimsg_{uuid.uuid4().hex[:20]}"
        await self._emitter.emit(AgentEvent(
            event_type=EventType.GENERIC_RESPONSE,
            session_id=session_id,
            agent_name="plan_mode",
            data={
                "message_id": message_id,
                "response": llm_response,
                "intent": "plan",
                "is_generic": True,
            },
        ))

        # ── 3. Persist to ChatHistory + memory (best-effort) ─────────
        project_id, workspace_id = self._resolve_project_details(
            project_uid, user_id, db,
        )

        if project_id is not None:
            now_iso = datetime.utcnow().isoformat()
            chat_data = {
                "chat_history": [
                    {"sender": "user", "prompt": prompt, "time": now_iso},
                    {
                        "sender": "assistant",
                        "ai_response": {"chat": llm_response},
                        "time": now_iso,
                    },
                ]
            }
            try:
                from app.services.v1.chat_history_service import ChatHistoryService
                await ChatHistoryService.save_final_accumulated_data(
                    project_id=str(project_id),
                    user_id=user_id,
                    workspace_id=workspace_id or 0,
                    final_chat_data=chat_data,
                )
                logger.info(f"Saved plan-mode chat history (project_id={project_id})")
            except Exception as exc:
                logger.warning(f"Failed to save chat history: {exc}")

            try:
                from app.services.v1.memory_service import memory_service, MemoryPhase
                await asyncio.to_thread(
                    memory_service.add_conversation_turn,
                    user_message=prompt,
                    ai_response=llm_response,
                    project_uid=project_uid,
                    project_id=project_id,
                    phase=MemoryPhase.CHAT,
                    user_id=user_id,
                    workspace_id=workspace_id,
                )
                logger.info(f"Saved plan-mode conversation to memory (phase=CHAT)")
            except Exception as exc:
                logger.warning(f"Failed to save conversation memory: {exc}")

        # ── 4. Finalize pipeline as DONE ──────────────────────────────
        # Build agent result for intent_agent
        intent_result = AgentResult(
            agent_name="intent_agent",
            trace_id=trace_id,
            state=AgentStateEnum.COMPLETED,
            output=agent_outputs.get("intent_agent", {}),
            has_checkpoint=True,
        )
        intent_result.finalize(AgentStateEnum.COMPLETED, output=intent_result.output)
        pipeline_result.agent_results.append(intent_result)
        await self._session.append_agent_result(session_id, intent_result)

        pipeline_state.transition(PipelineStateEnum.DONE)
        pipeline_result.finalize(PipelineStateEnum.DONE)

        # Finalize session + job
        await self._session.finalize(session_id, PipelineStateEnum.DONE, None)

        if job_id and db:
            try:
                JobService.complete_job(
                    db=db,
                    job_id=job_id,
                    output_data={
                        "session_id": session_id,
                        "pipeline": pipeline.name,
                        "mode": "plan",
                        "response_length": len(llm_response),
                    },
                )
            except Exception as exc:
                logger.warning(f"Failed to complete job: {exc}")

        await self._emit_pipeline_completed(
            session_id, pipeline.name, pipeline_result.duration_ms,
        )
        await self._emitter.close_session(session_id)

        logger.info(
            f"Plan mode completed: session={session_id} "
            f"response_len={len(llm_response)} success={success}"
        )

    @staticmethod
    def _resolve_project_details(
        project_uid: str, user_id: int, db=None,
    ) -> tuple[int | None, int | None]:
        """
        Resolve project_uid → (project_id, workspace_id) for storage.

        Returns (None, None) if the project cannot be found.
        """
        try:
            from app.models.project import Project

            if db is None:
                db = next(get_db())
            project = db.query(Project).filter(
                Project.project_uid == project_uid
            ).first()
            if project:
                return project.id, getattr(project, "workspace_id", None)
        except Exception as exc:
            logger.warning(
                f"Could not resolve project details for {project_uid}: {exc}"
            )
        return None, None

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