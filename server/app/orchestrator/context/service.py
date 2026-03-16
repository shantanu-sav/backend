"""
Orchestrator Context Service — Dual-Layer (Redis L1 + Postgres L2)
===================================================================

Central service for reading and writing agent context during pipeline
execution.  Mirrors the ``memory_service.py`` pattern but designed
specifically for orchestrator agent outputs.

Architecture::

    Write path:  Agent completes → Redis HSET (L1) + Postgres (L2)
    Read path:   Redis HGET (L1) → cache hit? return : Postgres (L2) → backfill Redis
    Invalidate:  Redis HDEL — next read auto-populates from Postgres

Design decisions:
    - Redis Hash per project (not per-phase keys): single HGETALL fetches
      everything; single EXPIRE manages TTL atomically.
    - Write-through cache: every write goes to both layers immediately.
    - Fully async: Postgres calls wrapped in ``run_in_executor`` so they
      never block the event loop.
    - Trace ID included in all logs and stored in context metadata.

Usage::

    from app.orchestrator.context import context_service

    # Write after agent completes
    await context_service.write_phase(
        project_uid="proj_abc",
        phase="design",
        data={"layout": "hero-features-cta"},
        agent_name="architecture_agent",
        user_id=1,
        workspace_id=1,
    )

    # Read single phase (Redis first → Postgres fallback)
    design = await context_service.read_phase("proj_abc", "design", user_id=1)

    # Read with upstream dependencies
    upstream = await context_service.read_with_dependencies(
        "proj_abc", "frontend", user_id=1,
    )
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List, Optional

from .keys import (
    project_hash_key,
    meta_hash_key,
    CTX_TTL_SECONDS,
    CTX_META_TTL_SECONDS,
)
from .models import PhaseContext, AgentContextSnapshot
from ..utils.trace import get_trace_id, get_session_id, get_trace_context, TraceContextLogger

logger = TraceContextLogger(__name__)


class OrchestratorContextService:
    """
    Dual-layer context management for orchestrator agents.

    Layer 1 (Redis):   Sub-millisecond reads, survives process restarts.
    Layer 2 (Postgres): Durable source of truth, survives Redis flushes.

    Pattern:
        - ``write_phase``  →  Redis HSET + Postgres INSERT/UPDATE
        - ``read_phase``   →  Redis HGET → miss → Postgres SELECT → backfill Redis
        - ``invalidate``   →  Redis HDEL (next read re-populates from Postgres)
    """

    def __init__(self) -> None:
        self._redis_available: bool = True  # Tracks Redis health for circuit-breaking

    # ------------------------------------------------------------------
    # Internal: Redis access (lazy, safe)
    # ------------------------------------------------------------------

    async def _get_redis(self):
        """
        Get async Redis connection. Returns None on failure (never raises).
        Logs errors with trace context so failures are never silent.
        """
        try:
            from app.core.redis_client import get_redis
            redis = await get_redis()
            self._redis_available = True
            return redis
        except Exception as exc:
            if self._redis_available:
                # Only log on state transition to avoid log spam
                logger.error(
                    f"Redis unavailable for context service: {exc}",
                    extra={"error_type": type(exc).__name__},
                )
            self._redis_available = False
            return None

    # ------------------------------------------------------------------
    # Internal: Postgres access (lazy, via ContextHistoryService)
    # ------------------------------------------------------------------

    def _get_context_history_service(self):
        """Lazy-load ContextHistoryService to avoid circular imports."""
        from app.services.v1.context_history_service import context_history_service
        return context_history_service

    def _get_project_id(self, project_uid: str) -> Optional[int]:
        """
        Resolve project_uid → project_id from database.

        Returns:
            Integer project ID, or None if not found.
        """
        try:
            from app.models.database import get_db
            from app.models.project import Project

            db = next(get_db())
            try:
                project = db.query(Project).filter(
                    Project.project_uid == project_uid
                ).first()
                return project.id if project else None
            finally:
                db.close()
        except Exception as exc:
            logger.error(
                f"Failed to resolve project_uid={project_uid} to project_id: {exc}",
                extra={"project_uid": project_uid, "error_type": type(exc).__name__},
            )
            return None

    # ==================================================================
    # WRITE
    # ==================================================================

    async def write_phase(
        self,
        project_uid: str,
        phase: str,
        data: Dict[str, Any],
        agent_name: str,
        user_id: int,
        workspace_id: Optional[int] = None,
        session_id: Optional[str] = None,
        trace_id: Optional[str] = None,
    ) -> bool:
        """
        Write phase context to Redis L1 + Postgres L2 (dual-write).

        Args:
            project_uid:  Project identifier.
            phase:        Phase name (e.g. "design", "intent").
            data:         Context payload dict produced by the agent.
            agent_name:   Name of the agent that produced this context.
            user_id:      User who owns this project.
            workspace_id: Optional workspace ID.
            session_id:   Optional session ID (auto-detected from context if not provided).
            trace_id:     Optional trace ID (auto-detected from context if not provided).

        Returns:
            True if at least one layer succeeded, False if both failed.
        """
        # Auto-populate trace context
        trace_id = trace_id or get_trace_id() or ""
        session_id = session_id or get_session_id() or ""

        if not project_uid or not phase:
            logger.error(
                "write_phase called with empty project_uid or phase — skipping",
                extra={"project_uid": project_uid, "phase": phase, "agent": agent_name},
            )
            return False

        # Build the PhaseContext model
        phase_ctx = PhaseContext(
            phase=phase,
            agent_name=agent_name,
            project_uid=project_uid,
            data=data,
            trace_id=trace_id,
            session_id=session_id,
        )

        redis_ok = False
        postgres_ok = False

        # ── L1: Redis HSET ────────────────────────────────────────
        redis_ok = await self._write_redis(project_uid, phase, phase_ctx)

        # ── L2: Postgres (non-blocking) ───────────────────────────
        postgres_ok = await self._write_postgres(
            project_uid, phase, data, agent_name, user_id, workspace_id,
        )

        if not redis_ok and not postgres_ok:
            logger.error(
                f"BOTH layers failed for write_phase — data loss risk! "
                f"project={project_uid} phase={phase} agent={agent_name}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "agent": agent_name,
                    "data_keys": list(data.keys()) if data else [],
                },
            )
            return False

        if not redis_ok:
            logger.warning(
                f"Redis L1 write failed, Postgres L2 succeeded: "
                f"project={project_uid} phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )
        if not postgres_ok:
            logger.warning(
                f"Postgres L2 write failed, Redis L1 succeeded: "
                f"project={project_uid} phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )

        logger.info(
            f"✅ Context written: phase={phase} agent={agent_name} "
            f"redis={'ok' if redis_ok else 'FAIL'} "
            f"postgres={'ok' if postgres_ok else 'FAIL'} "
            f"keys={list(data.keys()) if data else []}",
            extra={
                "project_uid": project_uid,
                "phase": phase,
                "agent": agent_name,
            },
        )
        return True

    async def _write_redis(
        self,
        project_uid: str,
        phase: str,
        phase_ctx: PhaseContext,
    ) -> bool:
        """Write a single phase to Redis Hash. Returns True on success."""
        redis = await self._get_redis()
        if redis is None:
            logger.warning(
                f"Redis unavailable — skipping L1 write for phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return False

        key = project_hash_key(project_uid)
        try:
            serialized = phase_ctx.model_dump_json()
            await redis.hset(key, phase, serialized)
            await redis.expire(key, CTX_TTL_SECONDS)

            # Also write metadata
            meta_key = meta_hash_key(project_uid)
            meta = json.dumps({
                "agent_name": phase_ctx.agent_name,
                "trace_id": phase_ctx.trace_id,
                "session_id": phase_ctx.session_id,
                "created_at": phase_ctx.created_at,
                "status": "completed",
                "data_keys": list(phase_ctx.data.keys()) if phase_ctx.data else [],
            })
            await redis.hset(meta_key, phase, meta)
            await redis.expire(meta_key, CTX_META_TTL_SECONDS)

            return True
        except Exception as exc:
            logger.error(
                f"Redis HSET failed for project={project_uid} phase={phase}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "error_type": type(exc).__name__,
                    "redis_key": key,
                },
            )
            return False

    async def _write_postgres(
        self,
        project_uid: str,
        phase: str,
        data: Dict[str, Any],
        agent_name: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> bool:
        """Write phase data to Postgres via ContextHistoryService. Returns True on success."""
        try:
            loop = asyncio.get_running_loop()
            project_id = await loop.run_in_executor(None, self._get_project_id, project_uid)
            if project_id is None:
                logger.warning(
                    f"Postgres L2 skipped — project not in DB yet: {project_uid} "
                    f"(Redis L1 is the source of truth until project is persisted)",
                    extra={"project_uid": project_uid, "phase": phase},
                )
                return False

            svc = self._get_context_history_service()

            # Build phase_data in the format ContextHistoryService expects
            # For orchestrator context, we store structured data as a "web"-like
            # replace (full replacement) rather than appending conversation turns.
            # We use the "web" phase pattern: replace entirely.
            phase_data = data

            effective_workspace_id = workspace_id
            if not effective_workspace_id:
                logger.warning(
                    f"Postgres L2 skipped — no workspace_id for project={project_uid} phase={phase}",
                    extra={"project_uid": project_uid, "phase": phase},
                )
                return False

            await svc.save_context_phase(
                project_uid=project_uid,
                project_id=project_id,
                user_id=user_id,
                workspace_id=effective_workspace_id,
                phase=f"orch_{phase}",  # Prefix to avoid collision with legacy phases
                phase_data=phase_data,
            )
            return True
        except Exception as exc:
            logger.error(
                f"Postgres write failed for project={project_uid} phase={phase}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "agent_name": agent_name,
                    "error_type": type(exc).__name__,
                },
            )
            return False

    # ==================================================================
    # READ — Single Phase
    # ==================================================================

    async def read_phase(
        self,
        project_uid: str,
        phase: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Read a single phase context. Redis L1 first → Postgres L2 fallback.

        On Postgres hit, backfills Redis (write-through cache pattern).

        Args:
            project_uid: Project identifier.
            phase:       Phase name to read.
            user_id:     User who owns the project.
            workspace_id: Optional workspace ID.

        Returns:
            Phase data dict, or empty dict ``{}`` if not found in either layer.
        """
        if not project_uid or not phase:
            logger.error(
                "read_phase called with empty project_uid or phase",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return {}

        # ── Try Redis L1 ─────────────────────────────────────────
        redis_result = await self._read_redis_phase(project_uid, phase)
        if redis_result is not None:
            logger.debug(
                f"Redis L1 cache HIT: project={project_uid} phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return redis_result

        # ── Fallback: Postgres L2 ────────────────────────────────
        logger.info(
            f"Redis L1 cache MISS — falling back to Postgres: "
            f"project={project_uid} phase={phase}",
            extra={"project_uid": project_uid, "phase": phase},
        )
        postgres_result = await self._read_postgres_phase(
            project_uid, phase, user_id, workspace_id,
        )

        if postgres_result:
            # Backfill Redis L1 from Postgres
            await self._backfill_redis_phase(project_uid, phase, postgres_result)

        return postgres_result

    async def _read_redis_phase(
        self, project_uid: str, phase: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Read a single phase from Redis Hash.

        Returns:
            Phase data dict on hit, None on miss or error.
        """
        redis = await self._get_redis()
        if redis is None:
            return None

        key = project_hash_key(project_uid)
        try:
            raw = await redis.hget(key, phase)
            if raw is None:
                return None

            if isinstance(raw, bytes):
                raw = raw.decode()

            phase_ctx = PhaseContext.model_validate_json(raw)
            return phase_ctx.data
        except Exception as exc:
            logger.error(
                f"Redis HGET parse failed for project={project_uid} phase={phase}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "error_type": type(exc).__name__,
                },
            )
            return None

    async def _read_postgres_phase(
        self,
        project_uid: str,
        phase: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read a single phase from Postgres. Returns data dict or ``{}``."""
        try:
            if not workspace_id:
                return {}

            svc = self._get_context_history_service()
            loop = asyncio.get_running_loop()

            # ContextHistoryService.get_context_phase is sync
            data = await loop.run_in_executor(
                None,
                svc.get_context_phase,
                project_uid,
                user_id,
                workspace_id,
                f"orch_{phase}",  # Match the prefixed key used in write
            )
            return data or {}
        except Exception as exc:
            logger.error(
                f"Postgres read failed for project={project_uid} phase={phase}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "error_type": type(exc).__name__,
                },
            )
            return {}

    async def _backfill_redis_phase(
        self,
        project_uid: str,
        phase: str,
        data: Dict[str, Any],
    ) -> None:
        """Backfill a single phase into Redis from Postgres data."""
        if not data:
            return

        redis = await self._get_redis()
        if redis is None:
            logger.warning(
                f"Cannot backfill Redis — unavailable: project={project_uid} phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return

        key = project_hash_key(project_uid)
        try:
            phase_ctx = PhaseContext(
                phase=phase,
                agent_name="backfill",
                project_uid=project_uid,
                data=data,
                trace_id=get_trace_id(),
                session_id=get_session_id(),
            )
            await redis.hset(key, phase, phase_ctx.model_dump_json())
            await redis.expire(key, CTX_TTL_SECONDS)
            logger.info(
                f"Backfilled Redis L1 from Postgres: project={project_uid} phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )
        except Exception as exc:
            logger.warning(
                f"Redis backfill failed (non-critical): project={project_uid} phase={phase}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "error_type": type(exc).__name__,
                },
            )

    # ==================================================================
    # READ — With Dependencies
    # ==================================================================

    async def read_with_dependencies(
        self,
        project_uid: str,
        phase: str,
        user_id: int,
        workspace_id: Optional[int] = None,
        include_current: bool = False,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Read context for a phase and all its upstream dependencies.

        Uses ``AgentPhase.get_dependencies()`` to determine the dependency
        chain, then fetches all phases in parallel with ``asyncio.gather``.

        Args:
            project_uid:     Project identifier.
            phase:           Target phase name.
            user_id:         User who owns the project.
            workspace_id:    Optional workspace ID.
            include_current: If True, also fetch the current phase's context.

        Returns:
            Dict mapping phase names to their data dicts.
            Example: ``{"intent": {...}, "design": {...}}``
        """
        from ..phases.phase_definitions import AgentPhase

        try:
            dependencies = AgentPhase.get_dependencies(phase)
        except Exception as exc:
            logger.error(
                f"Failed to resolve dependencies for phase={phase}: {exc}",
                extra={"phase": phase, "error_type": type(exc).__name__},
            )
            dependencies = []

        phases_to_fetch = list(dependencies)
        if include_current and phase not in phases_to_fetch:
            phases_to_fetch.append(phase)

        if not phases_to_fetch:
            logger.debug(
                f"No dependencies to fetch for phase={phase}",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return {}

        # Parallel fetch all phases
        tasks = [
            self.read_phase(project_uid, p, user_id, workspace_id)
            for p in phases_to_fetch
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        context: Dict[str, Dict[str, Any]] = {}
        for phase_name, result in zip(phases_to_fetch, results):
            if isinstance(result, Exception):
                logger.error(
                    f"Failed to fetch dependency phase={phase_name} "
                    f"for target={phase}: {result}",
                    extra={
                        "project_uid": project_uid,
                        "target_phase": phase,
                        "dependency_phase": phase_name,
                        "error_type": type(result).__name__,
                    },
                )
                context[phase_name] = {}
            else:
                context[phase_name] = result

        logger.info(
            f"Fetched {len(phases_to_fetch)} dependency phases for phase={phase}: "
            f"{[p for p in phases_to_fetch if context.get(p)]}",
            extra={
                "project_uid": project_uid,
                "phase": phase,
                "dependency_count": len(phases_to_fetch),
                "populated_count": sum(1 for v in context.values() if v),
            },
        )
        return context

    # ==================================================================
    # READ — All Phases
    # ==================================================================

    async def read_all(
        self,
        project_uid: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Read ALL phase contexts for a project.

        Tries Redis HGETALL first, falls back to Postgres.

        Returns:
            Dict mapping phase names to data dicts.
        """
        if not project_uid:
            logger.error("read_all called with empty project_uid")
            return {}

        # ── Try Redis L1 (HGETALL) ───────────────────────────────
        redis_result = await self._read_all_redis(project_uid)
        if redis_result is not None:
            logger.debug(
                f"Redis L1 HGETALL HIT: project={project_uid} phases={list(redis_result.keys())}",
                extra={"project_uid": project_uid, "phase_count": len(redis_result)},
            )
            return redis_result

        # ── Fallback: Postgres L2 ────────────────────────────────
        logger.info(
            f"Redis L1 HGETALL MISS — falling back to Postgres: project={project_uid}",
            extra={"project_uid": project_uid},
        )
        postgres_result = await self._read_all_postgres(project_uid, user_id, workspace_id)

        if postgres_result:
            # Backfill all phases into Redis
            await self._backfill_all_redis(project_uid, postgres_result)

        return postgres_result

    async def _read_all_redis(
        self, project_uid: str,
    ) -> Optional[Dict[str, Dict[str, Any]]]:
        """Read all phases from Redis Hash. Returns None on miss/error."""
        redis = await self._get_redis()
        if redis is None:
            return None

        key = project_hash_key(project_uid)
        try:
            raw_all = await redis.hgetall(key)
            if not raw_all:
                return None

            result: Dict[str, Dict[str, Any]] = {}
            for field, raw_value in raw_all.items():
                field_str = field.decode() if isinstance(field, bytes) else field
                raw_str = raw_value.decode() if isinstance(raw_value, bytes) else raw_value

                try:
                    phase_ctx = PhaseContext.model_validate_json(raw_str)
                    result[field_str] = phase_ctx.data
                except Exception as parse_exc:
                    logger.warning(
                        f"Failed to parse Redis phase={field_str} for project={project_uid}: "
                        f"{parse_exc}",
                        extra={
                            "project_uid": project_uid,
                            "phase": field_str,
                            "error_type": type(parse_exc).__name__,
                        },
                    )
                    # Skip corrupted entries instead of failing entirely
                    continue

            return result if result else None
        except Exception as exc:
            logger.error(
                f"Redis HGETALL failed for project={project_uid}: {exc}",
                extra={"project_uid": project_uid, "error_type": type(exc).__name__},
            )
            return None

    async def _read_all_postgres(
        self,
        project_uid: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Read all phases from Postgres via ContextHistoryService."""
        try:
            if not workspace_id:
                return {}

            svc = self._get_context_history_service()
            loop = asyncio.get_running_loop()

            full_context = await loop.run_in_executor(
                None,
                svc.get_context_history,
                project_uid,
                user_id,
                workspace_id,
            )

            if not full_context:
                return {}

            # Extract orchestrator phases (prefixed with "orch_")
            result: Dict[str, Dict[str, Any]] = {}
            for key, value in full_context.items():
                if key.startswith("orch_"):
                    phase_name = key[len("orch_"):]  # Strip prefix
                    result[phase_name] = value if isinstance(value, dict) else {}

            return result
        except Exception as exc:
            logger.error(
                f"Postgres read_all failed for project={project_uid}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "error_type": type(exc).__name__,
                },
            )
            return {}

    async def _backfill_all_redis(
        self,
        project_uid: str,
        phases_data: Dict[str, Dict[str, Any]],
    ) -> None:
        """Backfill all phases into Redis from Postgres data."""
        redis = await self._get_redis()
        if redis is None:
            logger.warning(
                f"Cannot backfill Redis — unavailable: project={project_uid}",
                extra={"project_uid": project_uid},
            )
            return

        key = project_hash_key(project_uid)
        backfilled = 0
        try:
            pipe = redis.pipeline()
            for phase, data in phases_data.items():
                if data:
                    phase_ctx = PhaseContext(
                        phase=phase,
                        agent_name="backfill",
                        project_uid=project_uid,
                        data=data,
                        trace_id=get_trace_id(),
                        session_id=get_session_id(),
                    )
                    pipe.hset(key, phase, phase_ctx.model_dump_json())
                    backfilled += 1

            pipe.expire(key, CTX_TTL_SECONDS)
            await pipe.execute()

            logger.info(
                f"Backfilled {backfilled} phases into Redis L1: project={project_uid}",
                extra={"project_uid": project_uid, "backfilled_count": backfilled},
            )
        except Exception as exc:
            logger.warning(
                f"Redis backfill_all failed (non-critical): project={project_uid}: {exc}",
                extra={"project_uid": project_uid, "error_type": type(exc).__name__},
            )

    # ==================================================================
    # WARM CACHE
    # ==================================================================

    async def warm_cache(
        self,
        project_uid: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> int:
        """
        Pre-load all Postgres phases into Redis at pipeline start.

        Call this right after session creation to ensure all subsequent
        agent reads hit Redis L1 instead of Postgres.

        Args:
            project_uid: Project identifier.
            user_id:     User ID.
            workspace_id: Workspace ID.

        Returns:
            Number of phases warmed into cache.
        """
        logger.info(
            f"Warming Redis L1 cache for project={project_uid}",
            extra={"project_uid": project_uid},
        )

        try:
            all_phases = await self._read_all_postgres(project_uid, user_id, workspace_id)
            if not all_phases:
                logger.info(
                    f"No existing phases to warm for project={project_uid}",
                    extra={"project_uid": project_uid},
                )
                return 0

            await self._backfill_all_redis(project_uid, all_phases)
            logger.info(
                f"Cache warmed: {len(all_phases)} phases loaded for project={project_uid}",
                extra={"project_uid": project_uid, "phase_count": len(all_phases)},
            )
            return len(all_phases)
        except Exception as exc:
            logger.error(
                f"Cache warming failed for project={project_uid}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "error_type": type(exc).__name__,
                },
            )
            return 0

    # ==================================================================
    # INVALIDATE
    # ==================================================================

    async def invalidate(
        self,
        project_uid: str,
        phase: Optional[str] = None,
    ) -> bool:
        """
        Invalidate Redis L1 cache. Next read re-populates from Postgres.

        Args:
            project_uid: Project identifier.
            phase:       Specific phase to invalidate.
                         If None, invalidates ALL phases for the project.

        Returns:
            True if invalidation succeeded, False on error.
        """
        redis = await self._get_redis()
        if redis is None:
            logger.warning(
                f"Cannot invalidate — Redis unavailable: project={project_uid}",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return False

        try:
            key = project_hash_key(project_uid)
            meta_key = meta_hash_key(project_uid)

            if phase:
                # Invalidate single phase
                await redis.hdel(key, phase)
                await redis.hdel(meta_key, phase)
                logger.info(
                    f"Invalidated Redis L1: project={project_uid} phase={phase}",
                    extra={"project_uid": project_uid, "phase": phase},
                )
            else:
                # Invalidate all phases for the project
                await redis.delete(key)
                await redis.delete(meta_key)
                logger.info(
                    f"Invalidated ALL Redis L1 phases: project={project_uid}",
                    extra={"project_uid": project_uid},
                )

            return True
        except Exception as exc:
            logger.error(
                f"Redis invalidation failed: project={project_uid} phase={phase}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "error_type": type(exc).__name__,
                },
            )
            return False

    # ==================================================================
    # METADATA
    # ==================================================================

    async def get_phase_metadata(
        self,
        project_uid: str,
        phase: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Read phase metadata from Redis.

        Args:
            project_uid: Project identifier.
            phase:       Specific phase (or None for all phases).

        Returns:
            Metadata dict for the phase, or dict of all phase metadata.
        """
        redis = await self._get_redis()
        if redis is None:
            logger.warning(
                "Cannot read metadata — Redis unavailable",
                extra={"project_uid": project_uid, "phase": phase},
            )
            return {}

        meta_key = meta_hash_key(project_uid)
        try:
            if phase:
                raw = await redis.hget(meta_key, phase)
                if raw is None:
                    return {}
                raw_str = raw.decode() if isinstance(raw, bytes) else raw
                return json.loads(raw_str)
            else:
                raw_all = await redis.hgetall(meta_key)
                result = {}
                for field, value in raw_all.items():
                    f = field.decode() if isinstance(field, bytes) else field
                    v = value.decode() if isinstance(value, bytes) else value
                    try:
                        result[f] = json.loads(v)
                    except (json.JSONDecodeError, TypeError):
                        logger.warning(
                            f"Failed to parse metadata for phase={f}: {v[:100]}",
                            extra={"project_uid": project_uid, "phase": f},
                        )
                return result
        except Exception as exc:
            logger.error(
                f"Metadata read failed: project={project_uid}: {exc}",
                extra={
                    "project_uid": project_uid,
                    "phase": phase,
                    "error_type": type(exc).__name__,
                },
            )
            return {}

    # ==================================================================
    # SNAPSHOT (Full Context)
    # ==================================================================

    async def get_snapshot(
        self,
        project_uid: str,
        user_id: int,
        workspace_id: Optional[int] = None,
    ) -> AgentContextSnapshot:
        """
        Build a full ``AgentContextSnapshot`` for the project.

        Reads all phases and wraps them in the snapshot model.

        Returns:
            AgentContextSnapshot with all available phase contexts.
        """
        all_data = await self.read_all(project_uid, user_id, workspace_id)

        phases: Dict[str, PhaseContext] = {}
        for phase_name, data in all_data.items():
            phases[phase_name] = PhaseContext(
                phase=phase_name,
                agent_name="snapshot",
                project_uid=project_uid,
                data=data,
                trace_id=get_trace_id(),
                session_id=get_session_id(),
            )

        return AgentContextSnapshot(
            project_uid=project_uid,
            phases=phases,
        )


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
context_service = OrchestratorContextService()
