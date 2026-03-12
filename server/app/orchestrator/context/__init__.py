"""
Orchestrator Context Package
==============================

Dual-layer context management for orchestrator agents.

Provides structured reading and writing of agent outputs with:
    - Redis L1 cache  (sub-ms reads, survives process restarts)
    - Postgres L2     (durable source of truth)

Usage::

    from app.orchestrator.context import context_service

    # Write phase context (dual-write: Redis + Postgres)
    await context_service.write_phase(
        project_uid="proj_abc",
        phase="design",
        data={"layout": "hero-features-cta"},
        agent_name="architecture_agent",
        user_id=1,
    )

    # Read phase context (Redis first → Postgres fallback)
    data = await context_service.read_phase("proj_abc", "design", user_id=1)

    # Read phase + all upstream dependencies
    upstream = await context_service.read_with_dependencies(
        "proj_abc", "frontend", user_id=1,
    )

    # Warm cache at pipeline start
    await context_service.warm_cache("proj_abc", user_id=1)

Exports:
    - context_service:        Singleton service instance
    - OrchestratorContextService: The service class
    - PhaseContext:            Pydantic model for a single phase's context
    - AgentContextSnapshot:   Pydantic model for all phases combined
"""

from .service import OrchestratorContextService, context_service
from .models import PhaseContext, AgentContextSnapshot

__all__ = [
    "OrchestratorContextService",
    "context_service",
    "PhaseContext",
    "AgentContextSnapshot",
]
