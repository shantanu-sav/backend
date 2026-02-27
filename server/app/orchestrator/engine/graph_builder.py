"""
LangGraph Pipeline Builder
===========================

Builds a LangGraph StateGraph from a PipelineConfig.

Converts the declarative PipelineConfig (steps with agent names) into
an executable LangGraph that handles sequential and parallel execution.

Supports retry logic and checkpoints for human-in-the-loop.
"""

from __future__ import annotations

import asyncio
import logging
import time
import traceback
from typing import Any

from langgraph.graph import StateGraph, END
from langgraph.types import Send
from sqlalchemy.orm import Session

from .graph_state import PipelineState
from .agent_factory import AgentFactory
from ..agents.base_agent import AgentContext, BaseAgent
from ..config import get_retry_config_manager
from ..config.circuit_breaker import get_circuit_breaker_manager, CircuitBreakerOpenError
from ..events.emitter import SSEEmitter
from ..events.models import AgentEvent, EventType
from ..schemas import (
    AgentStateEnum,
    PipelineConfig,
    PipelineStep,
)
from .session_manager import OrchestratorSessionManager
from .timeout import TimeoutEnforcer
from app.services.v1.job_service import JobService
from app.services.v1.session_service import SessionService
from app.schemas.v1.session import CheckpointStatus

# Trace ID support
from ..utils.trace import get_trace_context, TraceContextLogger
from ..exceptions import AgentTimeoutError, AgentExecutionError

logger = TraceContextLogger(__name__)  # Auto-includes trace_id


class GraphBuilder:
    """
    Builds a compiled LangGraph StateGraph from a PipelineConfig.
    
    Each agent becomes a node in the graph. Sequential steps are connected
    with simple edges, parallel steps fan out and converge.
    """
    
    def __init__(
        self,
        factory: AgentFactory,
        emitter: SSEEmitter,
        session_mgr: OrchestratorSessionManager,
        model_manager: Any,
        db: Session | None = None,
        job_id: int | None = None,
    ):
        self.factory = factory
        self.emitter = emitter
        self.session_mgr = session_mgr
        self.model_manager = model_manager
        self.db = db
        self.job_id = job_id
    
    def build(self, pipeline: PipelineConfig) -> StateGraph:
        """
        Build and compile a LangGraph StateGraph for the pipeline.
        
        Returns:
            Compiled graph ready for ainvoke()
        """
        graph = StateGraph(PipelineState)
        
        # Resolve steps and validate agents
        steps = pipeline.resolve_steps()
        all_names = pipeline.all_agent_names()
        
        # Validate all agents exist
        self.factory.resolve_pipeline(all_names)
        
        # Add a node for each unique agent
        for agent_name in all_names:
            agent = self.factory.get(agent_name)
            if agent:
                node_fn = self._make_agent_node(agent, pipeline.stop_on_failure)
                graph.add_node(agent_name, node_fn)
        
        # Build the flow: steps → edges
        # For simplicity, we'll chain steps sequentially
        # (parallel execution within a step handled by asyncio.gather in the node)
        prev_step_agents: list[str] | None = None
        
        for i, step in enumerate(steps):
            if i == 0:
                # First step: connect from START
                for agent_name in step.agents:
                    graph.add_edge("__start__", agent_name)
            else:
                # Connect previous step to current step
                if prev_step_agents:
                    for prev_agent in prev_step_agents:
                        for curr_agent in step.agents:
                            graph.add_edge(prev_agent, curr_agent)
            
            prev_step_agents = step.agents
        
        # Connect last step to END
        if prev_step_agents:
            for agent_name in prev_step_agents:
                graph.add_edge(agent_name, END)
        
        # Compile and return
        compiled = graph.compile()
        logger.info(
            f"LangGraph compiled: {len(all_names)} agents, "
            f"{len(steps)} steps, stop_on_failure={pipeline.stop_on_failure}"
        )
        return compiled
    
    def build_with_routing(
        self,
        pipeline: PipelineConfig,
        routing_functions: dict[str, callable] | None = None,
        sync_nodes: dict[str, callable] | None = None
    ) -> StateGraph:
        """
        Build LangGraph with conditional routing support.
        
        This enhanced builder supports:
        - Conditional edges for dynamic routing
        - Fan-out using Send API for parallel execution
        - Sync barrier nodes for fan-in synchronization
        - Backward compatibility with simple pipelines
        
        Args:
            pipeline: Pipeline configuration
            routing_functions: Dict of {node_name: routing_function}
                Routing functions can return:
                - Single string: next node name
                - List[Send]: fan-out to multiple parallel branches
            sync_nodes: Dict of {node_name: sync_function}
                Sync functions merge results from parallel branches
        
        Returns:
            Compiled LangGraph StateGraph
        
        Example::
        
            # Define routing
            routing = {
                "intent": route_by_plan,  # Returns "full"/"fix"/"feature"
                "route_precode": route_precode_fanout,  # Returns List[Send]
            }
            
            # Define sync nodes
            syncs = {
                "sync_precode": sync_precode_node
            }
            
            # Build graph
            graph = builder.build_with_routing(pipeline, routing, syncs)
        """
        routing_functions = routing_functions or {}
        sync_nodes = sync_nodes or {}
        
        graph = StateGraph(PipelineState)
        
        # Resolve steps and validate agents
        steps = pipeline.resolve_steps()
        all_names = pipeline.all_agent_names()
        
        # Validate all agents exist
        self.factory.resolve_pipeline(all_names)
        
        # Add agent nodes
        for agent_name in all_names:
            agent = self.factory.get(agent_name)
            if agent:
                node_fn = self._make_agent_node(agent, pipeline.stop_on_failure)
                graph.add_node(agent_name, node_fn)
        
        # Add sync barrier nodes
        for sync_name, sync_fn in sync_nodes.items():
            graph.add_node(sync_name, sync_fn)
        
        # Build edges with routing support
        # For now, use simple sequential flow if no routing specified
        # (This maintains backward compatibility)
        
        if not routing_functions:
            # Fall back to standard build logic
            prev_step_agents: list[str] | None = None
            
            for i, step in enumerate(steps):
                if i == 0:
                    for agent_name in step.agents:
                        graph.add_edge("__start__", agent_name)
                else:
                    if prev_step_agents:
                        for prev_agent in prev_step_agents:
                            for curr_agent in step.agents:
                                graph.add_edge(prev_agent, curr_agent)
                
                prev_step_agents = step.agents
            
            if prev_step_agents:
                for agent_name in prev_step_agents:
                    graph.add_edge(agent_name, END)
        else:
            # Build graph with routing
            # Note: This is a simplified implementation
            # Full implementation would parse pipeline config for edge mappings
            # For now, edges must be configured manually in routing functions
            
            # Start edge (typically to first agent like "intent")
            if steps:
                first_agent = steps[0].agents[0]
                graph.add_edge("__start__", first_agent)
            
            # Add conditional edges based on routing functions
            for node_name, route_fn in routing_functions.items():
                # Check if this is a fan-out router (returns List[Send])
                # vs single-path router (returns string)
                # LangGraph handles this automatically based on return type
                
                # For fan-out routers, don't specify path_map
                # For single-path routers, path_map is required
                # We'll use a marker in the routing function to distinguish
                
                # Simple approach: If function name contains "fanout",
                # treat as fan-out, else as single-path
                if "fanout" in node_name or "fanout" in route_fn.__name__:
                    # Fan-out router - no path_map
                    graph.add_conditional_edges(node_name, route_fn)
                else:
                    # Single-path router - needs path_map
                    # Path map should be provided in pipeline metadata
                    # For now, use a default mapping
                    path_map = {
                        "full": "design",
                        "fix": "repair",
                        "feature": "integration",
                        "skip": END,
                        "review": "review",
                        "audit": "audit",
                        "deploy": "deploy",
                        "repair": "repair",
                    }
                    graph.add_conditional_edges(node_name, route_fn, path_map)
            
            logger.info(
                f"Graph built with routing: {len(routing_functions)} routers, "
                f"{len(sync_nodes)} sync nodes"
            )
        
        # Compile and return
        compiled = graph.compile()
        logger.info(
            f"LangGraph compiled with routing: {len(all_names)} agents, "
            f"{len(steps)} steps"
        )
        return compiled
    
    def _make_agent_node(self, agent: BaseAgent, stop_on_failure: bool):
        """
        Create a node function that wraps a BaseAgent.
        
        The node receives PipelineState, executes the agent, updates state,
        and emits SSE events.
        
        Supports automatic retry with configurable limits and checkpoints
        for human-in-the-loop.
        """
        
        async def node(state: PipelineState) -> dict[str, Any]:
            """Agent node function with retry and checkpoint support."""
            session_id = state["session_id"]
            trace_id = state.get("trace_id")  # Extract trace_id from state
            agent_name = agent.name
            
            # Get retry configuration
            retry_mgr = get_retry_config_manager()
            retry_config = retry_mgr.get_config(agent_name)
            
            # Check for pending HITL interrupts (replaces old Redis-polling pause)
            from ..hitl import human_loop_manager
            pending = await human_loop_manager.get_pending_for_session(session_id)
            if pending:
                logger.info(
                    f"Session has {len(pending)} pending HITL interrupt(s), "
                    f"waiting for resolution...",
                    extra={"agent": agent_name},
                )
            
            # Get project_uid for checkpoint tracking
            project_uid = state.get("project_uid", session_id)
            
            # Load checkpoint if exists (for resume scenarios)
            checkpoint = await self.session_mgr.get_checkpoint(session_id, agent_name)
            
            # Build agent context
            context = AgentContext({
                "session_id": session_id,
                "project_uid": state["project_uid"],
                "user_id": state["user_id"],
                "prompt": state["prompt"],
                "agent_outputs": state.get("agent_outputs", {}),
                "emitter": self.emitter,
                "model_manager": self.model_manager,
                "metadata": state.get("metadata", {}),
                "checkpoint": checkpoint,  # Pass checkpoint to agent
                "current_agent": agent_name,  # For HITL context binding
            })
            
            # Retry loop
            current_retry = await self.session_mgr.get_retry_count(session_id, agent_name)
            max_retries = retry_config.max_retries
            
            # Get circuit breaker manager
            breaker_mgr = get_circuit_breaker_manager()
            
            while current_retry <= max_retries:
                is_retry = current_retry > 0
                
                # ═════════════════════════════════════════════════════════
                # CIRCUIT BREAKER CHECK
                # ═════════════════════════════════════════════════════════
                if not breaker_mgr.can_execute(agent_name):
                    error_msg = f"Circuit breaker is OPEN - failing fast"
                    logger.error(
                        f"Circuit breaker blocked execution",
                        extra={
                            "agent": agent_name,
                            "state": "OPEN",
                        }
                    )
                    
                    await self.emitter.emit(AgentEvent(
                        event_type=EventType.AGENT_FAILED,
                        session_id=session_id,
                        agent_name=agent_name,
                        data={
                            "error": error_msg,
                            "circuit_breaker": "OPEN",
                            "retry_count": current_retry,
                        },
                    ))
                    
                    return {
                        "agent_outputs": {agent_name: {}},
                        "errors": [f"{agent_name}: {error_msg}"],
                    }
                
                # Update session: this agent is running
                await self.session_mgr._update(session_id, {
                    "current_agent": agent_name,
                })
                
                # --- DUAL CHECKPOINT TRACKING (Database + Redis) ---
                # 1. Database tracking (PostgreSQL via JobService)
                if self.job_id and self.db:
                    try:
                        JobService.start_checkpoint(self.db, self.job_id, agent_name)
                    except Exception as e:
                        logger.warning(f"⚠️  Failed to start DB checkpoint: {e}")
                
                # 2. Redis tracking (SessionService)
                try:
                    await SessionService.update_checkpoint(
                        project_uid=project_uid,
                        checkpoint_name=agent_name,
                        status=CheckpointStatus.PROCESSING,
                        job_type="orchestrator"
                    )
                except Exception as e:
                    logger.warning(f"⚠️ Failed to start Redis checkpoint: {e}")
                
                # Emit started event
                await self.emitter.emit(AgentEvent(
                    event_type=EventType.AGENT_STARTED,
                    session_id=session_id,
                    agent_name=agent_name,
                    data={"retry": current_retry, "is_retry": is_retry},
                ))
                
                started_at = time.time()
                
                try:
                    # Validate input
                    await agent.validate_input(context)
                    
                    # Execute agent (all agents are LangGraph-based)
                    enforcer = TimeoutEnforcer()
                    output = await enforcer.run(
                        coro=self._execute_graph_agent(agent, context),
                        timeout_seconds=agent.timeout_seconds,
                        label=agent_name,
                    )
                    
                    timed_out = enforcer.timed_out
                    
                    if timed_out:
                        error_msg = f"Timeout after {agent.timeout_seconds}s"
                        await agent.on_cancel()
                        
                        # ═════════════════════════════════════════════════════════
                        # CIRCUIT BREAKER: Record Timeout Failure
                        # ═════════════════════════════════════════════════════════
                        timeout_error = AgentTimeoutError(
                            agent_name=agent_name,
                            timeout_seconds=agent.timeout_seconds,
                            trace_id=get_trace_context().get("trace_id"),
                            session_id=session_id,
                        )
                        breaker_mgr.record_failure(agent_name, timeout_error)
                        
                        # Check if should retry timeout
                        if retry_mgr.should_retry(agent_name, current_retry, timed_out=True):
                            current_retry = await self.session_mgr.increment_retry_count(
                                session_id, agent_name
                            )
                            # Use exponential backoff delay
                            delay = retry_mgr.get_retry_delay(agent_name, current_retry - 1)
                            logger.warning(
                                f"Agent timed out, retrying in {delay}s (exponential backoff)",
                                extra={
                                    "agent": agent_name,
                                    "attempt": f"{current_retry}/{max_retries}",
                                    "timeout": agent.timeout_seconds,
                                    "backoff_delay": delay,
                                }
                            )
                            await asyncio.sleep(delay)
                            continue  # Retry
                        
                        # No more retries, fail
                        await self.emitter.emit(AgentEvent(
                            event_type=EventType.AGENT_FAILED,
                            session_id=session_id,
                            agent_name=agent_name,
                            data={"error": error_msg, "retry_count": current_retry},
                        ))
                        
                        return {
                            "agent_outputs": {agent_name: {}},
                            "errors": [f"{agent_name}: {error_msg}"],
                        }
                    
                    # Success! Save checkpoint if enabled
                    if retry_config.checkpoint_enabled and output:
                        # Save to Redis (session manager)
                        await self.session_mgr.save_checkpoint(
                            session_id=session_id,
                            agent_name=agent_name,
                            checkpoint_data=output,
                        )
                        
                        # --- DUAL CHECKPOINT TRACKING: Complete checkpoint ---
                        # 1. Database tracking (PostgreSQL via JobService)
                        if self.job_id and self.db:
                            try:
                                JobService.complete_checkpoint(
                                    self.db, 
                                    self.job_id, 
                                    {"agent": agent_name, "output_keys": list(output.keys())}
                                )
                            except Exception as e:
                                logger.warning(f"⚠️  Failed to complete DB checkpoint: {e}")
                        
                        # 2. Redis tracking (SessionService)
                        try:
                            await SessionService.update_checkpoint(
                                project_uid=project_uid,
                                checkpoint_name=agent_name,
                                status=CheckpointStatus.COMPLETED,
                                db_ref={"session_id": session_id, "agent": agent_name},
                                job_type="orchestrator"
                            )
                            logger.info(f"✅ Checkpoint completed: {agent_name}")
                        except Exception as e:
                            logger.warning(f"⚠️ Failed to complete Redis checkpoint: {e}")
                    
                    duration_ms = round((time.time() - started_at) * 1000, 2)
                    
                    # ═════════════════════════════════════════════════════════
                    # CIRCUIT BREAKER: Record Success
                    # ═════════════════════════════════════════════════════════
                    breaker_mgr.record_success(agent_name)
                    
                    await self.emitter.emit(AgentEvent(
                        event_type=EventType.AGENT_COMPLETED,
                        session_id=session_id,
                        agent_name=agent_name,
                        data={"duration_ms": duration_ms, "retry_count": current_retry},
                    ))
                    
                    # Return success
                    return {
                        "agent_outputs": {agent_name: output or {}},
                    }
                
                except Exception as exc:
                    tb = traceback.format_exc()
                    error_msg = f"{type(exc).__name__}: {exc}"
                    
                    # ═════════════════════════════════════════════════════════
                    # CIRCUIT BREAKER: Record Exception Failure
                    # ═════════════════════════════════════════════════════════
                    breaker_mgr.record_failure(agent_name, exc)
                    
                    # Enhanced error logging with trace context
                    error_context = get_trace_context(
                        agent=agent_name,
                        error_type=type(exc).__name__,
                        retry_count=current_retry,
                    )
                    logger.error(
                        f"Agent failed: {error_msg}",
                        extra=error_context,
                        exc_info=True
                    )
                    
                    # Check if should retry exception
                    if retry_mgr.should_retry(agent_name, current_retry, timed_out=False):
                        current_retry = await self.session_mgr.increment_retry_count(
                            session_id, agent_name
                        )
                        # Use exponential backoff delay
                        delay = retry_mgr.get_retry_delay(agent_name, current_retry - 1)
                        logger.warning(
                            f"Agent failed, retrying in {delay}s (exponential backoff)",
                            extra={
                                "agent": agent_name,
                                "attempt": f"{current_retry}/{max_retries}",
                                "error": error_msg,
                                "backoff_delay": delay,
                            }
                        )
                        await asyncio.sleep(delay)
                        continue  # Retry
                    
                    # No more retries, fail
                    # --- DUAL CHECKPOINT TRACKING: Mark as failed ---
                    if self.job_id and self.db:
                        try:
                            JobService.fail_checkpoint(self.db, self.job_id, error_msg)
                        except Exception as e:
                            logger.warning(f"⚠️  Failed to mark DB checkpoint as failed: {e}")
                    
                    try:
                        await SessionService.update_checkpoint(
                            project_uid=project_uid,
                            checkpoint_name=agent_name,
                            status=CheckpointStatus.FAILED,
                            message=error_msg,
                            job_type="orchestrator"
                        )
                    except Exception as e:
                        logger.warning(f"⚠️ Failed to mark Redis checkpoint as failed: {e}")
                    
                    duration_ms = round((time.time() - started_at) * 1000, 2)
                    await self.emitter.emit(AgentEvent(
                        event_type=EventType.AGENT_FAILED,
                        session_id=session_id,
                        agent_name=agent_name,
                        data={"error": error_msg, "duration_ms": duration_ms, "retry_count": current_retry},
                    ))
                    
                    return {
                        "agent_outputs": {agent_name: {}},
                        "errors": [f"{agent_name}: {error_msg}"],
                    }
            
            # Should never reach here (loop exits via return)
            return {
                "agent_outputs": {agent_name: {}},
                "errors": [f"{agent_name}: Max retries exceeded"],
            }
        
        return node
    
    async def _execute_graph_agent(
        self, agent: BaseAgent, context: AgentContext
    ) -> dict[str, Any]:
        """
        Build and invoke a LangGraph-based agent's StateGraph.
        
        All agents are now graph-based, so this method builds the agent's
        graph and invokes it with initial state.
        """
        agent_name = agent.name
        logger.info(
            f"🔧 [{agent_name}] Building agent graph (type={agent.agent_type.value}, "
            f"timeout={agent.timeout_seconds}s, llm={agent.preferred_llm})"
        )
        
        # Build the agent's graph
        graph = agent.build_graph(context)
        
        # Handle agents that return None (not yet implemented)
        if graph is None:
            logger.warning(
                f"⚠️  [{agent_name}] build_graph() returned None — agent not yet implemented. "
                f"Returning empty output."
            )
            return {"status": "not_implemented", "agent": agent_name}
        
        # Build initial state for the agent's graph
        initial_state: dict[str, Any] = {
            "prompt": context.prompt,
            "session_id": context.session_id,
            "project_uid": context.project_uid,
            "user_id": context.user_id,
            "agent_outputs": context.get("agent_outputs", {}),
            "metadata": context.get("metadata", {}),
        }
        
        logger.info(f"▶️  [{agent_name}] Invoking agent graph with prompt length={len(context.prompt)}")
        
        # Invoke the graph
        started = time.time()
        final_state = await graph.ainvoke(initial_state)
        elapsed_ms = round((time.time() - started) * 1000, 2)
        
        logger.info(f"✅ [{agent_name}] Agent graph completed in {elapsed_ms}ms")
        
        # Extract output from final state
        if isinstance(final_state, dict):
            # Return the final state as the agent output
            # Remove internal keys that shouldn't be in output
            output = {k: v for k, v in final_state.items() 
                     if k not in {"session_id", "project_uid", "user_id", "metadata"}}
            logger.info(
                f"📦 [{agent_name}] Output keys: {list(output.keys())}"
            )
            return output
        
        # Fallback for non-dict returns
        return {"result": final_state}

