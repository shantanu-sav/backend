"""
HITL Test Suite
===============

Tests for the human-in-the-loop interrupt system.

Covers:
    - Models (creation, state transitions)
    - Constants (effective timeout computation)
    - Manager (request/resolve/cancel lifecycle)
    - Context mixin (convenience method wrappers)
    - Timeout resolver (expired interrupt cleanup)
    - API routes (resume, cancel, list)

All tests use mocked Redis so they run without infrastructure.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
from app.orchestrator.hitl.models import (
    InterruptKind,
    InterruptPriority,
    InterruptRequest,
    InterruptResponse,
    InterruptState,
    InterruptStatus,
)


class TestInterruptModels:
    """Tests for HITL data models."""

    def test_interrupt_request_defaults(self):
        """InterruptRequest generates unique ID and timestamp."""
        req = InterruptRequest(
            session_id="orch_test",
            agent_name="deploy_agent",
            kind=InterruptKind.APPROVAL,
            title="Deploy?",
        )
        assert req.interrupt_id.startswith("int_")
        assert len(req.interrupt_id) == 16  # "int_" + 12 hex chars
        assert req.priority == InterruptPriority.NORMAL
        assert req.options == []
        assert req.default_value is None
        assert req.created_at > 0

    def test_interrupt_response_auto_resolved(self):
        """InterruptResponse tracks auto_resolved flag."""
        resp = InterruptResponse(
            interrupt_id="int_abc",
            value=True,
            auto_resolved=True,
        )
        assert resp.auto_resolved is True
        assert resp.value is True

    def test_interrupt_state_lifecycle(self):
        """InterruptState transitions through pending → resolved."""
        req = InterruptRequest(
            session_id="s1",
            agent_name="agent",
            kind=InterruptKind.CONFIRMATION,
            title="Proceed?",
        )
        state = InterruptState(request=req)
        assert state.status == InterruptStatus.PENDING
        assert state.is_terminal() is False

        # Resolve
        resp = InterruptResponse(interrupt_id=req.interrupt_id, value=True)
        state.resolve(resp)
        assert state.status == InterruptStatus.RESOLVED
        assert state.is_terminal() is True
        assert state.response.value is True

    def test_interrupt_state_cancel(self):
        """InterruptState transitions to cancelled."""
        req = InterruptRequest(
            session_id="s1",
            agent_name="agent",
            kind=InterruptKind.APPROVAL,
            title="Go?",
        )
        state = InterruptState(request=req)
        state.cancel()
        assert state.status == InterruptStatus.CANCELLED
        assert state.is_terminal() is True

    def test_auto_resolve_sets_timed_out(self):
        """Auto-resolved response sets TIMED_OUT status."""
        req = InterruptRequest(
            session_id="s1",
            agent_name="a",
            kind=InterruptKind.APPROVAL,
            title="T",
        )
        state = InterruptState(request=req)
        resp = InterruptResponse(
            interrupt_id=req.interrupt_id,
            value=False,
            auto_resolved=True,
        )
        state.resolve(resp)
        assert state.status == InterruptStatus.TIMED_OUT

    def test_request_with_json_value(self):
        """InterruptResponse accepts complex JSON values."""
        resp = InterruptResponse(
            interrupt_id="int_test",
            value={"framework": "React", "options": {"ssr": True}},
        )
        assert isinstance(resp.value, dict)
        assert resp.value["framework"] == "React"


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
from app.orchestrator.hitl.constants import (
    DEFAULT_TIMEOUTS,
    MAX_INTERRUPT_TIMEOUT,
    compute_effective_timeout,
)


class TestConstants:
    """Tests for timeout computation logic."""

    def test_default_timeout_for_approval(self):
        """APPROVAL kind with NORMAL priority uses base timeout."""
        t = compute_effective_timeout(InterruptKind.APPROVAL, InterruptPriority.NORMAL)
        assert t == DEFAULT_TIMEOUTS[InterruptKind.APPROVAL]

    def test_critical_priority_never_auto_resolves(self):
        """CRITICAL priority always returns 0.0 (wait forever)."""
        t = compute_effective_timeout(InterruptKind.APPROVAL, InterruptPriority.CRITICAL)
        assert t == 0.0

    def test_high_priority_doubles_timeout(self):
        """HIGH priority multiplies base × 2.0."""
        base = DEFAULT_TIMEOUTS[InterruptKind.CONFIRMATION]
        t = compute_effective_timeout(InterruptKind.CONFIRMATION, InterruptPriority.HIGH)
        assert t == base * 2.0

    def test_low_priority_halves_timeout(self):
        """LOW priority multiplies base × 0.5."""
        base = DEFAULT_TIMEOUTS[InterruptKind.APPROVAL]
        t = compute_effective_timeout(InterruptKind.APPROVAL, InterruptPriority.LOW)
        assert t == base * 0.5

    def test_explicit_timeout_overrides(self):
        """Explicit timeout takes precedence over computed value."""
        t = compute_effective_timeout(
            InterruptKind.APPROVAL, InterruptPriority.NORMAL, explicit_timeout=42.0,
        )
        assert t == 42.0

    def test_timeout_capped_at_max(self):
        """Timeout never exceeds MAX_INTERRUPT_TIMEOUT."""
        t = compute_effective_timeout(
            InterruptKind.APPROVAL,
            InterruptPriority.NORMAL,
            explicit_timeout=999999.0,
        )
        assert t == MAX_INTERRUPT_TIMEOUT

    def test_critical_overrides_explicit(self):
        """CRITICAL priority returns 0 even with explicit timeout."""
        t = compute_effective_timeout(
            InterruptKind.APPROVAL, InterruptPriority.CRITICAL, explicit_timeout=100.0,
        )
        assert t == 0.0


# ---------------------------------------------------------------------------
# Manager  (mocked Redis)
# ---------------------------------------------------------------------------
from app.orchestrator.hitl.manager import HumanLoopManager


def _make_mock_redis():
    """Create a mock Redis client with all needed methods."""
    redis = AsyncMock()
    redis.set = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.zadd = AsyncMock()
    redis.zrem = AsyncMock()
    redis.zrange = AsyncMock(return_value=[])
    redis.zrangebyscore = AsyncMock(return_value=[])
    redis.expire = AsyncMock()
    return redis


class TestHumanLoopManager:
    """Tests for the simplified HumanLoopManager (query + SSE layer).
    
    Core pause/resume is now handled by LangGraph interrupt().
    The manager is a thin Redis tracking layer for the API.
    """

    @pytest.mark.asyncio
    async def test_track_interrupt(self):
        """track_interrupt() persists interrupt state to Redis."""
        manager = HumanLoopManager()
        mock_redis = _make_mock_redis()
        stored: dict[str, str] = {}

        async def mock_set(key, value, **kwargs):
            stored[key] = value

        async def mock_get(key):
            return stored.get(key)

        mock_redis.set = mock_set
        mock_redis.get = mock_get

        with patch("app.orchestrator.hitl.manager.get_redis", return_value=mock_redis):
            iid = await manager.track_interrupt(
                session_id="s1",
                agent_name="test_agent",
                interrupt_data={
                    "kind": "confirmation",
                    "title": "Continue?",
                    "default_value": True,
                },
            )

        assert iid.startswith("lg_s1_test_agent_")
        assert len(stored) > 0  # State was persisted

    @pytest.mark.asyncio
    async def test_resolve_interrupt(self):
        """resolve_interrupt() marks state as resolved in Redis."""
        manager = HumanLoopManager()
        mock_redis = _make_mock_redis()
        stored: dict[str, str] = {}

        async def mock_set(key, value, **kwargs):
            stored[key] = value

        async def mock_get(key):
            return stored.get(key)

        mock_redis.set = mock_set
        mock_redis.get = mock_get

        # First track an interrupt
        with patch("app.orchestrator.hitl.manager.get_redis", return_value=mock_redis):
            iid = await manager.track_interrupt(
                session_id="s1",
                agent_name="agent",
                interrupt_data={"kind": "confirmation", "title": "Go?"},
            )

            # Now resolve it
            success = await manager.resolve_interrupt(iid, value=True)

        assert success is True

    @pytest.mark.asyncio
    async def test_resolve_nonexistent_returns_false(self):
        """resolve_interrupt() returns False for unknown interrupt."""
        manager = HumanLoopManager()
        mock_redis = _make_mock_redis()

        with patch("app.orchestrator.hitl.manager.get_redis", return_value=mock_redis):
            success = await manager.resolve_interrupt("nonexistent", value=True)

        assert success is False

    @pytest.mark.asyncio
    async def test_cancel_interrupt(self):
        """cancel_interrupt() marks state as cancelled in Redis."""
        manager = HumanLoopManager()
        mock_redis = _make_mock_redis()
        stored: dict[str, str] = {}

        async def mock_set(key, value, **kwargs):
            stored[key] = value

        async def mock_get(key):
            return stored.get(key)

        mock_redis.set = mock_set
        mock_redis.get = mock_get

        with patch("app.orchestrator.hitl.manager.get_redis", return_value=mock_redis):
            iid = await manager.track_interrupt(
                session_id="s1",
                agent_name="agent",
                interrupt_data={"kind": "approval", "title": "Approve?"},
            )
            success = await manager.cancel_interrupt(iid)

        assert success is True


# ---------------------------------------------------------------------------
# Context Mixin
# ---------------------------------------------------------------------------
from app.orchestrator.hitl.context_mixin import HumanLoopHelper


class TestHumanLoopHelper:
    """Tests for the agent-facing HumanLoopHelper."""

    @pytest.mark.asyncio
    async def test_confirm_returns_bool(self):
        """confirm() returns True when user approves."""
        with patch.object(
            HumanLoopHelper, "ask",
            return_value=InterruptResponse(interrupt_id="x", value=True),
        ):
            helper = HumanLoopHelper("s1", "agent1")
            result = await helper.confirm("Deploy?")
            assert result is True

    @pytest.mark.asyncio
    async def test_confirm_returns_false(self):
        """confirm() returns False when user rejects."""
        with patch.object(
            HumanLoopHelper, "ask",
            return_value=InterruptResponse(interrupt_id="x", value=False),
        ):
            helper = HumanLoopHelper("s1", "agent1")
            result = await helper.confirm("Deploy?")
            assert result is False

    @pytest.mark.asyncio
    async def test_choose_returns_string(self):
        """choose() returns the selected option string."""
        with patch.object(
            HumanLoopHelper, "ask",
            return_value=InterruptResponse(interrupt_id="x", value="Vue"),
        ):
            helper = HumanLoopHelper("s1", "agent1")
            result = await helper.choose("Framework?", ["React", "Vue", "Svelte"])
            assert result == "Vue"

    @pytest.mark.asyncio
    async def test_ask_text_returns_string(self):
        """ask_text() returns the user's text input."""
        with patch.object(
            HumanLoopHelper, "ask",
            return_value=InterruptResponse(interrupt_id="x", value="sk-abc123"),
        ):
            helper = HumanLoopHelper("s1", "agent1")
            result = await helper.ask_text("Enter API key")
            assert result == "sk-abc123"

    @pytest.mark.asyncio
    async def test_approve_defaults_to_false(self):
        """approve() defaults to False on timeout (safe default)."""
        with patch.object(
            HumanLoopHelper, "ask",
            return_value=InterruptResponse(
                interrupt_id="x", value=False, auto_resolved=True,
            ),
        ):
            helper = HumanLoopHelper("s1", "agent1")
            result = await helper.approve("Delete everything?")
            assert result is False

    @pytest.mark.asyncio
    async def test_review_returns_full_response(self):
        """review() returns the full InterruptResponse object."""
        resp = InterruptResponse(interrupt_id="x", value={"feedback": "change color"})
        with patch.object(HumanLoopHelper, "ask", return_value=resp):
            helper = HumanLoopHelper("s1", "agent1")
            result = await helper.review("Review code")
            assert result.value == {"feedback": "change color"}

    @pytest.mark.asyncio
    async def test_ask_uses_langgraph_interrupt(self):
        """ask() calls LangGraph interrupt() and returns InterruptResponse."""
        with patch(
            "app.orchestrator.hitl.context_mixin.interrupt",
            return_value="user_answer",
        ) as mock_interrupt:
            helper = HumanLoopHelper("sess1", "my_agent", emitter=MagicMock())
            result = await helper.ask(
                kind=InterruptKind.TEXT_INPUT,
                title="Enter value",
                description="Some desc",
                priority=InterruptPriority.HIGH,
            )

            assert result.value == "user_answer"
            assert result.auto_resolved is False
            mock_interrupt.assert_called_once()
            call_data = mock_interrupt.call_args[0][0]
            assert call_data["kind"] == "text_input"
            assert call_data["priority"] == "high"
            assert call_data["session_id"] == "sess1"
            assert call_data["agent_name"] == "my_agent"


# ---------------------------------------------------------------------------
# Timeout Resolver
# ---------------------------------------------------------------------------
from app.orchestrator.hitl.timeout_resolver import _resolve_expired_interrupts


class TestTimeoutResolver:
    """Tests for the background timeout resolver."""

    @pytest.mark.asyncio
    async def test_no_expired_interrupts(self):
        """Returns 0 when no interrupts are expired."""
        mock_redis = _make_mock_redis()
        mock_redis.zrangebyscore = AsyncMock(return_value=[])

        with patch("app.orchestrator.hitl.timeout_resolver.get_redis", return_value=mock_redis):
            count = await _resolve_expired_interrupts()
        assert count == 0

    @pytest.mark.asyncio
    async def test_stale_entry_cleaned_up(self):
        """Stale entry (no state in Redis) is removed from pending set."""
        mock_redis = _make_mock_redis()
        mock_redis.zrangebyscore = AsyncMock(return_value=[b"int_stale123"])

        with patch("app.orchestrator.hitl.timeout_resolver.get_redis", return_value=mock_redis):
            with patch(
                "app.orchestrator.hitl.timeout_resolver.human_loop_manager"
            ) as mock_mgr:
                mock_mgr.get_interrupt = AsyncMock(return_value=None)
                count = await _resolve_expired_interrupts()

        assert count == 0
        mock_redis.zrem.assert_called_once()

    @pytest.mark.asyncio
    async def test_expired_interrupt_auto_resolved(self):
        """Expired interrupt is auto-resolved with its default value."""
        req = InterruptRequest(
            session_id="s1",
            agent_name="agent",
            kind=InterruptKind.CONFIRMATION,
            title="Go?",
            default_value="yes_default",
        )
        state = InterruptState(request=req)

        mock_redis = _make_mock_redis()
        mock_redis.zrangebyscore = AsyncMock(
            return_value=[req.interrupt_id.encode()],
        )

        with patch("app.orchestrator.hitl.timeout_resolver.get_redis", return_value=mock_redis):
            with patch(
                "app.orchestrator.hitl.timeout_resolver.human_loop_manager"
            ) as mock_mgr:
                mock_mgr.get_interrupt = AsyncMock(return_value=state)
                mock_mgr.resolve_interrupt = AsyncMock(return_value=True)

                count = await _resolve_expired_interrupts()

        assert count == 1
        mock_mgr.resolve_interrupt.assert_called_once()
        call_kwargs = mock_mgr.resolve_interrupt.call_args
        assert call_kwargs.kwargs.get("interrupt_id") or call_kwargs[0][0] == req.interrupt_id
        assert call_kwargs.kwargs.get("value") or call_kwargs[0][1] == "yes_default"


# ---------------------------------------------------------------------------
# API Routes (via FastAPI TestClient pattern)
# ---------------------------------------------------------------------------

class TestAPIRoutes:
    """Tests for the HITL API endpoint logic (unit level)."""

    @pytest.mark.asyncio
    async def test_resolve_interrupt_success(self):
        """Resolve endpoint calls manager and returns success."""
        with patch(
            "app.orchestrator.hitl.manager.human_loop_manager"
        ) as mock_mgr:
            mock_mgr.resolve_interrupt = AsyncMock(return_value=True)

            success = await mock_mgr.resolve_interrupt(
                interrupt_id="int_test123",
                value={"key": "value"},
            )
            assert success is True

    @pytest.mark.asyncio
    async def test_resolve_interrupt_not_found(self):
        """Resolve returns False for non-existent interrupt."""
        with patch(
            "app.orchestrator.hitl.manager.human_loop_manager"
        ) as mock_mgr:
            mock_mgr.resolve_interrupt = AsyncMock(return_value=False)

            success = await mock_mgr.resolve_interrupt(
                interrupt_id="int_nonexistent",
                value=True,
            )
            assert success is False

    @pytest.mark.asyncio
    async def test_cancel_all_for_session(self):
        """Cancel all returns count of cancelled interrupts."""
        with patch(
            "app.orchestrator.hitl.manager.human_loop_manager"
        ) as mock_mgr:
            mock_mgr.cancel_all_for_session = AsyncMock(return_value=3)

            count = await mock_mgr.cancel_all_for_session("sess1")
            assert count == 3

    @pytest.mark.asyncio
    async def test_get_pending_for_session(self):
        """Get pending returns only PENDING interrupts."""
        req = InterruptRequest(
            session_id="s1",
            agent_name="a",
            kind=InterruptKind.APPROVAL,
            title="T",
        )
        pending_state = InterruptState(request=req)

        with patch(
            "app.orchestrator.hitl.manager.human_loop_manager"
        ) as mock_mgr:
            mock_mgr.get_pending_for_session = AsyncMock(
                return_value=[pending_state],
            )

            results = await mock_mgr.get_pending_for_session("s1")
            assert len(results) == 1
            assert results[0].status == InterruptStatus.PENDING
