"""
Dual-Layer LangGraph Checkpointer (Redis + PostgreSQL)
=======================================================

Implements a two-tier checkpointing strategy:

    Layer 1 — **Redis** (primary / hot):
        Fast read/write for active pipeline sessions.
        Sub-millisecond checkpoint lookups during normal execution.
        Ideal for HITL interrupt/resume within a worker lifecycle.

    Layer 2 — **PostgreSQL** (secondary / persistent):
        Durable checkpoint store that survives Redis eviction and restarts.
        Used as fallback when Redis misses (cold resume, long HITL pauses).
        Provides an audit trail of all checkpoints.

Write path:
    Every checkpoint is written to BOTH Redis and PostgreSQL concurrently
    (fire-and-forget for PG if Redis succeeds, but we await both for safety).

Read path:
    1. Try Redis first (fast).
    2. On miss → fall back to PostgreSQL (durable).
    3. On PG hit → backfill Redis (warm the cache for subsequent reads).

Usage::

    from .checkpointer import get_checkpointer, close_checkpointer

    checkpointer = await get_checkpointer()
    graph = builder.compile(checkpointer=checkpointer)

    # On shutdown:
    await close_checkpointer()
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, AsyncIterator, Optional, Sequence, Tuple

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    ChannelVersions,
)
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.redis_client import redis_client as _app_redis_client
from app.core.config import settings
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)

# ---------------------------------------------------------------------------
# Redis saver: always use AppRedisCheckpointSaver (works with plain Redis).
# The official langgraph-checkpoint-redis requires Redis Stack (RediSearch +
# RedisJSON modules) which plain redis:7-alpine does not include.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Lightweight Redis Checkpoint Saver using existing redis_client
# ---------------------------------------------------------------------------

_CHECKPOINT_TTL = 3600  # 1 hour TTL for cached checkpoints
_KEY_PREFIX = "lg_checkpoint"


class AppRedisCheckpointSaver(BaseCheckpointSaver):
    """
    Lightweight Redis checkpoint saver backed by the app's existing ``redis_client``.

    Used as the L1 (hot cache) layer when ``langgraph-checkpoint-redis`` is not
    installed.  PostgreSQL remains the authoritative (L2) store, so data loss
    from Redis eviction / TTL expiry is non-critical.

    Stores checkpoint data as JSON strings with a configurable TTL.
    """

    def __init__(self, redis_conn, *, ttl: int = _CHECKPOINT_TTL) -> None:
        super().__init__()
        self._redis = redis_conn  # redis.asyncio.Redis (from redis_client.redis)
        self._ttl = ttl

    # -- key helpers --------------------------------------------------------

    @staticmethod
    def _ck_key(thread_id: str, checkpoint_ns: str = "") -> str:
        ns = checkpoint_ns or "default"
        return f"{_KEY_PREFIX}:{thread_id}:{ns}"

    @staticmethod
    def _writes_key(thread_id: str, checkpoint_id: str, checkpoint_ns: str = "") -> str:
        ns = checkpoint_ns or "default"
        return f"{_KEY_PREFIX}:writes:{thread_id}:{ns}:{checkpoint_id}"

    # -- read ---------------------------------------------------------------

    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")

        key = self._ck_key(thread_id, checkpoint_ns)
        raw = await self._redis.get(key)
        if raw is None:
            return None

        try:
            record = json.loads(raw)
            checkpoint = record["checkpoint"]
            checkpoint_id = checkpoint.get("id", "")

            # Return config with checkpoint_id so LangGraph can locate
            # the correct pending writes for interrupt/resume.
            result_config = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": checkpoint_id,
                }
            }

            # NOTE: pending_writes are NOT loaded from Redis.
            # LangGraph interrupt values are complex Python objects that
            # json.dumps(default=str) corrupts into plain strings.
            # DualLayerCheckpointer enriches with PG pending_writes.
            return CheckpointTuple(
                config=result_config,
                checkpoint=checkpoint,
                metadata=record.get("metadata", {}),
                parent_config=record.get("parent_config"),
            )
        except Exception as e:
            logger.warning(f"Failed to deserialize Redis checkpoint: {e}")
            return None

    async def alist(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """Redis cache does not track history; PG handles listing."""
        return
        yield  # noqa: makes this an async generator

    # -- write --------------------------------------------------------------

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = checkpoint["id"]

        key = self._ck_key(thread_id, checkpoint_ns)

        parent_config = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": config["configurable"].get("checkpoint_id", ""),
            }
        }

        record = {
            "checkpoint": checkpoint,
            "metadata": metadata,
            "parent_config": parent_config,
        }

        await self._redis.set(key, json.dumps(record, default=str), ex=self._ttl)

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[Tuple[str, Any]],
        task_id: str,
    ) -> None:
        thread_id = config["configurable"]["thread_id"]
        checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
        checkpoint_id = config["configurable"].get("checkpoint_id", "")

        key = self._writes_key(thread_id, checkpoint_id, checkpoint_ns)

        # Use a Redis hash keyed by task_id so writes from different
        # tasks within the same checkpoint are not overwritten.
        serialized = json.dumps(
            [{"channel": ch, "value": val} for ch, val in writes],
            default=str,
        )
        await self._redis.hset(key, task_id, serialized)
        await self._redis.expire(key, self._ttl)

    # -- setup / diagnostics ------------------------------------------------

    async def asetup(self) -> None:
        """No-op — the app redis_client is already initialized."""
        pass


# ---------------------------------------------------------------------------
# Dual Layer Checkpointer
# ---------------------------------------------------------------------------


class DualLayerCheckpointer(BaseCheckpointSaver):
    """
    Composite checkpointer: Redis (fast) + PostgreSQL (durable).

    Implements the LangGraph ``BaseCheckpointSaver`` interface so it can be
    used as a drop-in replacement for any single-backend saver.

    Architecture::

        ┌─────────────────────────────────────────────┐
        │            DualLayerCheckpointer            │
        │                                             │
        │  ┌───────────────┐   ┌──────────────────┐  │
        │  │  Redis (L1)   │   │ PostgreSQL (L2)  │  │
        │  │  • fast r/w   │   │ • durable store  │  │
        │  │  • hot cache  │   │ • cold fallback  │  │
        │  └───────┬───────┘   └────────┬─────────┘  │
        │          │     Writes: both   │             │
        │          │     Reads: L1→L2   │             │
        └──────────┴────────────────────┴─────────────┘
    """

    def __init__(
        self,
        redis_saver: Any | None,
        postgres_saver: AsyncPostgresSaver,
    ) -> None:
        super().__init__()
        self._redis: Any | None = redis_saver
        self._pg: AsyncPostgresSaver = postgres_saver

    @property
    def has_redis(self) -> bool:
        return self._redis is not None

    # ------------------------------------------------------------------
    # CONFIG PROPERTY (required by BaseCheckpointSaver)
    # ------------------------------------------------------------------
    @property
    def config_specs(self) -> list:
        """Return config specs from the PostgreSQL saver (canonical source)."""
        return self._pg.config_specs

    # ------------------------------------------------------------------
    # GET TUPLE  (read path: Redis → PostgreSQL)
    # ------------------------------------------------------------------
    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        """
        Retrieve a checkpoint.  Redis first, PostgreSQL fallback.

        Redis L1 caches the checkpoint (all primitives) but CANNOT cache
        ``pending_writes`` — LangGraph interrupt values are complex Python
        objects that JSON serialisation corrupts.  So on a Redis hit we
        enrich the result with ``pending_writes`` from PostgreSQL.

        On a PostgreSQL hit (Redis miss), the checkpoint is backfilled
        into Redis so subsequent reads are fast.
        """
        # --- Layer 1: Redis ---
        if self.has_redis:
            try:
                result = await self._redis.aget_tuple(config)
                if result is not None:
                    logger.debug("Checkpoint hit in Redis (L1)")
                    # Redis cannot faithfully serialise pending_writes
                    # (interrupt values are complex Python objects).
                    # Fetch from PG so Command(resume=) works correctly.
                    try:
                        pg_result = await self._pg.aget_tuple(config)
                        if pg_result and pg_result.pending_writes:
                            result = CheckpointTuple(
                                config=result.config,
                                checkpoint=result.checkpoint,
                                metadata=result.metadata,
                                parent_config=result.parent_config,
                                pending_writes=pg_result.pending_writes,
                            )
                    except Exception as e:
                        logger.warning(
                            f"PG pending_writes enrichment failed (non-critical): {e}"
                        )
                    return result
                logger.debug("Checkpoint miss in Redis, falling back to PostgreSQL")
            except Exception as e:
                logger.warning(f"Redis checkpoint read failed, falling to PG: {e}")

        # --- Layer 2: PostgreSQL ---
        try:
            result = await self._pg.aget_tuple(config)
            if result is not None:
                logger.debug("Checkpoint hit in PostgreSQL (L2)")
                # Backfill Redis for future fast reads
                if self.has_redis:
                    try:
                        await self._redis.aput(
                            result.config,
                            result.checkpoint,
                            result.metadata,
                            result.parent_config or {},
                        )
                        logger.debug("Backfilled checkpoint into Redis")
                    except Exception as e:
                        logger.warning(f"Redis backfill failed (non-critical): {e}")
                return result
        except Exception as e:
            logger.error(f"PostgreSQL checkpoint read failed: {e}")

        return None

    # ------------------------------------------------------------------
    # LIST  (iterate checkpoints — uses PostgreSQL as source of truth)
    # ------------------------------------------------------------------
    async def alist(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """
        List checkpoints.  Uses PostgreSQL as the source of truth
        since it has the complete history.
        """
        async for checkpoint_tuple in self._pg.alist(
            config, filter=filter, before=before, limit=limit
        ):
            yield checkpoint_tuple

    # ------------------------------------------------------------------
    # PUT  (write path: both Redis and PostgreSQL concurrently)
    # ------------------------------------------------------------------
    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """
        Write checkpoint to both Redis and PostgreSQL concurrently.

        Redis write is fire-and-forget (best effort).
        PostgreSQL write is authoritative — its returned config is used.
        """
        pg_task = self._pg.aput(config, checkpoint, metadata, new_versions)

        if self.has_redis:
            redis_task = self._safe_redis_put(config, checkpoint, metadata, new_versions)
            # Run both concurrently; PG result is authoritative
            results = await asyncio.gather(pg_task, redis_task, return_exceptions=True)

            # Check PG result
            pg_result = results[0]
            if isinstance(pg_result, Exception):
                logger.error(f"PostgreSQL checkpoint write failed: {pg_result}")
                raise pg_result

            # Log Redis failures (non-critical)
            redis_result = results[1]
            if isinstance(redis_result, Exception):
                logger.warning(f"Redis checkpoint write failed (non-critical): {redis_result}")

            return pg_result
        else:
            # No Redis — just write to PG
            return await pg_task

    async def _safe_redis_put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """Redis write with exception isolation."""
        try:
            return await self._redis.aput(config, checkpoint, metadata, new_versions)
        except Exception as e:
            logger.warning(f"Redis aput failed: {e}")
            raise

    # ------------------------------------------------------------------
    # PUT WRITES  (write channel data to both layers)
    # ------------------------------------------------------------------
    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[Tuple[str, Any]],
        task_id: str,
    ) -> None:
        """
        Write pending sends / channel writes to both layers.
        """
        pg_task = self._pg.aput_writes(config, writes, task_id)

        if self.has_redis:
            redis_task = self._safe_redis_put_writes(config, writes, task_id)
            results = await asyncio.gather(pg_task, redis_task, return_exceptions=True)

            pg_result = results[0]
            if isinstance(pg_result, Exception):
                logger.error(f"PostgreSQL aput_writes failed: {pg_result}")
                raise pg_result

            redis_result = results[1]
            if isinstance(redis_result, Exception):
                logger.warning(f"Redis aput_writes failed (non-critical): {redis_result}")
        else:
            await pg_task

    async def _safe_redis_put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[Tuple[str, Any]],
        task_id: str,
    ) -> None:
        """Redis put_writes with exception isolation."""
        try:
            await self._redis.aput_writes(config, writes, task_id)
        except Exception as e:
            logger.warning(f"Redis aput_writes failed: {e}")
            raise

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    @property
    def mode(self) -> str:
        """Return human-readable mode string."""
        return "redis+postgres" if self.has_redis else "postgres-only"

    def get_status(self) -> dict[str, Any]:
        """
        Return diagnostic info for health checks and monitoring.

        Example::

            checkpointer = await get_checkpointer()
            print(checkpointer.get_status())
            # {'mode': 'redis+postgres', 'redis': True, 'postgres': True}
        """
        return {
            "mode": self.mode,
            "redis": self.has_redis,
            "postgres": True,  # PG is always required
        }

    def __repr__(self) -> str:
        return f"DualLayerCheckpointer(mode={self.mode})"

    # ------------------------------------------------------------------
    # Inspection helpers (for API endpoints)
    # ------------------------------------------------------------------

    async def get_latest_checkpoint(
        self,
        session_id: str,
    ) -> Optional[dict[str, Any]]:
        """
        Get the latest checkpoint for a session (by thread_id).

        Returns a serializable dict with checkpoint metadata and state keys.
        Returns None if no checkpoint exists.
        """
        config: RunnableConfig = {"configurable": {"thread_id": session_id}}

        try:
            result = await self.aget_tuple(config)
            if result is None:
                return None

            checkpoint = result.checkpoint
            metadata = result.metadata

            return {
                "thread_id": session_id,
                "checkpoint_id": checkpoint.get("id", "unknown"),
                "checkpoint_ts": checkpoint.get("ts", ""),
                "channel_keys": list(checkpoint.get("channel_values", {}).keys()),
                "channel_versions": dict(checkpoint.get("channel_versions", {})),
                "metadata": dict(metadata) if metadata else {},
                "source": "redis" if self.has_redis else "postgres",
                "has_parent": result.parent_config is not None,
            }
        except Exception as e:
            logger.error(f"Failed to get checkpoint for session {session_id}: {e}")
            return None

    async def get_checkpoint_history(
        self,
        session_id: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """
        List checkpoint history for a session (newest first).

        Uses PostgreSQL as source of truth (has complete history).
        """
        config: RunnableConfig = {"configurable": {"thread_id": session_id}}
        history: list[dict[str, Any]] = []

        try:
            async for item in self.alist(config, limit=limit):
                checkpoint = item.checkpoint
                metadata = item.metadata

                history.append({
                    "checkpoint_id": checkpoint.get("id", "unknown"),
                    "checkpoint_ts": checkpoint.get("ts", ""),
                    "channel_keys": list(checkpoint.get("channel_values", {}).keys()),
                    "metadata": dict(metadata) if metadata else {},
                    "has_parent": item.parent_config is not None,
                })
        except Exception as e:
            logger.error(f"Failed to list checkpoints for session {session_id}: {e}")

        return history


# ═══════════════════════════════════════════════════════════════════════
# Singleton management
# ═══════════════════════════════════════════════════════════════════════

_checkpointer: Optional[DualLayerCheckpointer] = None
_pg_cm = None  # PostgreSQL async context manager
_lock = asyncio.Lock()


def _build_pg_conninfo() -> str:
    """
    Build a psycopg3-compatible connection string from DATABASE_URL.

    SQLAlchemy URLs use ``postgresql+asyncpg://`` or ``postgresql://``
    but psycopg3 needs ``postgresql://`` (no driver suffix).
    """
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise RuntimeError(
            "DATABASE_URL environment variable is not set. "
            "Cannot initialize LangGraph PostgreSQL checkpointer."
        )

    # Strip SQLAlchemy driver suffixes
    for prefix in (
        "postgresql+asyncpg://",
        "postgresql+psycopg2://",
        "postgresql+psycopg://",
    ):
        if url.startswith(prefix):
            url = "postgresql://" + url[len(prefix):]
            break

    # Ensure it starts with postgresql://
    if not url.startswith("postgresql://") and not url.startswith("postgres://"):
        raise RuntimeError(
            f"DATABASE_URL must start with postgresql:// — got: {url[:30]}..."
        )

    return url


async def get_checkpointer() -> DualLayerCheckpointer:
    """
    Return the singleton ``DualLayerCheckpointer``, creating it on first call.

    Initializes both Redis (L1) and PostgreSQL (L2) savers.
    Redis L1 uses the existing ``redis_client`` from ``app.core.redis_client``.
    If Redis is unavailable, falls back to PostgreSQL-only mode.

    Uses an async lock to prevent race conditions when multiple coroutines
    call this simultaneously during startup.
    """
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    async with _lock:
        # Double-check after acquiring lock
        if _checkpointer is not None:
            return _checkpointer

        # ── Layer 2: PostgreSQL (always required) ──
        pg_conninfo = _build_pg_conninfo()
        logger.info("Initializing PostgreSQL checkpointer (L2 — durable)...")

        global _pg_cm
        _pg_cm = AsyncPostgresSaver.from_conn_string(pg_conninfo)
        pg_saver = await _pg_cm.__aenter__()
        await pg_saver.setup()
        logger.info("✅ PostgreSQL checkpointer ready (L2)")

        # ── Layer 1: Redis (best-effort) using existing redis_client ──
        redis_saver = None
        try:
            # Ensure the app's Redis connection is initialized
            await _app_redis_client.initialize()
            redis_conn = _app_redis_client.redis

            # Use lightweight saver backed by the existing redis_client
            # (works with plain Redis — no Redis Stack modules needed)
            logger.info("Initializing AppRedisCheckpointSaver (L1 — fast cache)...")
            redis_saver = AppRedisCheckpointSaver(redis_conn)
            await redis_saver.asetup()
            logger.info("✅ AppRedisCheckpointSaver ready (L1)")
        except Exception as e:
            logger.warning(
                f"⚠️  Redis checkpointer init failed — running PG-only mode: {e}"
            )
            redis_saver = None

        # ── Compose dual-layer ──
        _checkpointer = DualLayerCheckpointer(
            redis_saver=redis_saver,
            postgres_saver=pg_saver,
        )

        mode = "Redis (L1) + PostgreSQL (L2)" if redis_saver else "PostgreSQL-only"
        logger.info(f"✅ DualLayerCheckpointer ready — mode: {mode}")
        return _checkpointer


async def close_checkpointer() -> None:
    """Close both checkpoint backend connections. Call on app shutdown."""
    global _checkpointer, _pg_cm

    # Note: Redis (L1) uses AppRedisCheckpointSaver backed by the shared
    # redis_client singleton — no separate connection to close here.

    # Close PostgreSQL (L2)
    if _pg_cm is not None:
        try:
            await _pg_cm.__aexit__(None, None, None)
            logger.info("PostgreSQL checkpointer (L2) closed")
        except Exception as e:
            logger.warning(f"Error closing PostgreSQL checkpointer: {e}")
        _pg_cm = None

    _checkpointer = None
    logger.info("DualLayerCheckpointer fully closed")


async def get_checkpoint_status() -> dict[str, Any]:
    """
    Return checkpointer health info without initializing if not started.

    Safe to call from health check endpoints.
    """
    if _checkpointer is not None:
        return {
            "initialized": True,
            **_checkpointer.get_status(),
        }
    return {
        "initialized": False,
        "mode": "not_started",
        "redis": False,
        "postgres": False,
    }
