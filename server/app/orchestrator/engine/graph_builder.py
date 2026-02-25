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
from sqlalchemy.orm import Session

from .graph_state import PipelineState
from .agent_factory import AgentFactory
from ..agents.base_agent import AgentContext, BaseAgent
from ..config import get_retry_config_manager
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

logger = logging.getLogger(__name__)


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
            agent_name = agent.name
            
            # Get retry configuration
            retry_mgr = get_retry_config_manager()
            retry_config = retry_mgr.get_config(agent_name)
            
            # Check if session is paused
            if await self.session_mgr.is_paused(session_id):
                logger.info(f"Session {session_id} is paused, waiting for resume...")
                # Poll until resumed (could also use Redis pub/sub for efficiency)
                while await self.session_mgr.is_paused(session_id):
                    await asyncio.sleep(1)
                logger.info(f"Session {session_id} resumed, continuing agent '{agent_name}'")
            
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
            })
            
            # Retry loop
            current_retry = await self.session_mgr.get_retry_count(session_id, agent_name)
            max_retries = retry_config.max_retries
            
            while current_retry <= max_retries:
                is_retry = current_retry > 0
                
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
                        status=CheckpointStatus.RUNNING,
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
                        
                        # Check if should retry timeout
                        if retry_mgr.should_retry(agent_name, current_retry, timed_out=True):
                            current_retry = await self.session_mgr.increment_retry_count(
                                session_id, agent_name
                            )
                            delay = retry_mgr.get_retry_delay(agent_name)
                            logger.warning(
                                f"Agent '{agent_name}' timed out, retrying in {delay}s "
                                f"(attempt {current_retry}/{max_retries})"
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
                    logger.error(f"Agent '{agent_name}' failed: {error_msg}\n{tb}")
                    
                    # Check if should retry exception
                    if retry_mgr.should_retry(agent_name, current_retry, timed_out=False):
                        current_retry = await self.session_mgr.increment_retry_count(
                            session_id, agent_name
                        )
                        delay = retry_mgr.get_retry_delay(agent_name)
                        logger.warning(
                            f"Agent '{agent_name}' failed, retrying in {delay}s "
                            f"(attempt {current_retry}/{max_retries})"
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
        # Build the agent's graph
        graph = agent.build_graph(context)
        
        # Build initial state for the agent's graph
        initial_state: dict[str, Any] = {
            "prompt": context.prompt,
            "session_id": context.session_id,
            "project_uid": context.project_uid,
            "user_id": context.user_id,
            "agent_outputs": context.get("agent_outputs", {}),
            "metadata": context.get("metadata", {}),
        }
        
        # Invoke the graph
        final_state = await graph.ainvoke(initial_state)
        
        # Extract output from final state
        if isinstance(final_state, dict):
            # Return the final state as the agent output
            # Remove internal keys that shouldn't be in output
            output = {k: v for k, v in final_state.items() 
                     if k not in {"session_id", "project_uid", "user_id", "metadata"}}
            return output
        
        # Fallback for non-dict returns
        return {"result": final_state}

