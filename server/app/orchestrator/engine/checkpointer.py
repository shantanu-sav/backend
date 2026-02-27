"""
LangGraph Checkpointer (PostgreSQL)
====================================

Provides a singleton ``AsyncPostgresSaver`` from ``langgraph-checkpoint-postgres``
that is shared across all orchestrator pipeline executions.

The checkpointer stores LangGraph state snapshots in PostgreSQL, enabling:
    - Durable checkpoints that survive process restarts
    - Resume from any checkpoint (after HITL interrupts, failures, etc.)
    - Multi-process safe — no asyncio.Event limitations

Usage::

    from .checkpointer import get_checkpointer, close_checkpointer

    checkpointer = await get_checkpointer()
    graph = builder.compile(checkpointer=checkpointer)

    # On shutdown:
    await close_checkpointer()
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

logger = logging.getLogger(__name__)

# Module-level singleton
_checkpointer: Optional[AsyncPostgresSaver] = None
_checkpointer_cm = None  # async context manager from from_conn_string()
_lock = asyncio.Lock()


def _build_async_conninfo() -> str:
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

    # psycopg3 accepts both postgresql:// and postgres://
    return url


async def get_checkpointer() -> AsyncPostgresSaver:
    """
    Return the singleton ``AsyncPostgresSaver``, creating it on first call.

    Uses an async lock to prevent race conditions when multiple coroutines
    call this simultaneously during startup.

    The first call also runs ``setup()`` which creates the checkpoint
    tables if they don't exist (idempotent ``CREATE TABLE IF NOT EXISTS``).
    """
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    async with _lock:
        # Double-check after acquiring lock (another coroutine may have created it)
        if _checkpointer is not None:
            return _checkpointer

        conninfo = _build_async_conninfo()
        logger.info("Initializing LangGraph PostgreSQL checkpointer...")

        # from_conn_string() returns an async context manager;
        # we must __aenter__ it to get the actual AsyncPostgresSaver.
        global _checkpointer_cm
        _checkpointer_cm = AsyncPostgresSaver.from_conn_string(conninfo)
        _checkpointer = await _checkpointer_cm.__aenter__()
        await _checkpointer.setup()

        logger.info("✅ LangGraph PostgreSQL checkpointer ready")
        return _checkpointer


async def close_checkpointer() -> None:
    """Close the checkpointer connection pool. Call on app shutdown."""
    global _checkpointer, _checkpointer_cm
    if _checkpointer_cm is not None:
        try:
            await _checkpointer_cm.__aexit__(None, None, None)
        except Exception as e:
            logger.warning(f"Error closing checkpointer: {e}")
        _checkpointer = None
        _checkpointer_cm = None
        logger.info("LangGraph checkpointer closed")
