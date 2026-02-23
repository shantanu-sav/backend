"""
Agent Orchestrator System
=========================

Internal orchestration framework for the Vibe Coder backend.
Called by workers/services — NOT exposed as its own API.

Architecture Overview:
    orchestrator/
    ├── engine/              # Core engine: orchestrator, state machine, timeout,
    │                        #   agent registry, session manager
    ├── events/              # SSE event emission (agent_started, agent_progress, etc.)
    ├── agents/              # All agent implementations (each in its own sub-package)
    │   ├── base_agent.py    # Abstract base class every agent extends
    │   └── intent_agent/    # Proof-of-concept: Intent Agent
    └── schemas/             # Pydantic models for the orchestrator domain

Usage (from a worker or service):
    from app.orchestrator.engine.orchestrator import orchestrator
    from app.orchestrator.schemas import PipelineConfig, PipelineStep

    pipeline = PipelineConfig(
        name="generation",
        steps=[
            PipelineStep(agents=["intent_agent"]),
            PipelineStep(agents=["code_gen", "style_gen"], parallel=True),
        ],
    )
    result = await orchestrator.run(session_id, pipeline, prompt, project_uid, user_id)

Key Design Decisions:
    - Pipelines are step-based: each step runs one or more agents
    - Steps with parallel=True run their agents concurrently (asyncio.gather)
    - Sequential steps flow outputs to the next step
    - Up to 100 concurrent pipelines via asyncio.Semaphore
    - Each agent has its own timeout, configured at registration
    - SSE events fire within 100ms of every state change
    - Session ID is the single correlation key across all agents
    - Agents communicate via a shared AgentContext dict (immutable reads, append-only writes)
"""
