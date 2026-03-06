"""TODO 2.6 — Timeout Handler.

Celery Beat periodic task that checks for expired HITL approvals
and applies the configured timeout policy.

Runs every 60 seconds. Queries sessions with status="paused" and
an expired ``approval_timeout`` timestamp.

Policies:
- auto_approve_30m:   Auto-approve → enqueue resume task
- pause_indefinitely: No action until session expires (7 days)
- notify_and_extend:  Send notification, extend deadline 1 hour

This module defines the timeout checker logic. The actual Celery
Beat schedule registration happens in Phase 4 (Celery Task Layer).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from savannah.models.hitl import TimeoutPolicy

logger = logging.getLogger("savannah.hitl.timeouts")


class TimeoutChecker:
    """Checks for expired HITL approvals and applies timeout policies.

    Injected with a session store and a task enqueuer. The Celery Beat
    periodic task calls ``check_all()`` every 60 seconds.

    Usage::

        checker = TimeoutChecker(session_store, task_enqueuer)
        await checker.check_all()
    """

    def __init__(
        self,
        session_store: Any | None = None,
        task_enqueuer: Any | None = None,
        notification_service: Any | None = None,
    ):
        """
        Args:
            session_store: Must implement:
                ``async get_paused_sessions() -> list[dict]``
                ``async update_session(session_id, **fields)``
            task_enqueuer: Must implement:
                ``async enqueue_resume(build_id, action, feedback=None)``
            notification_service: Optional. Must implement:
                ``async notify_timeout_warning(session_id, user_id, checkpoint, deadline)``
        """
        self._sessions = session_store
        self._enqueuer = task_enqueuer
        self._notifier = notification_service

    async def check_all(self) -> list[dict[str, Any]]:
        """Check all paused sessions for expired approvals.

        Returns a list of actions taken (for logging/monitoring).
        """
        if self._sessions is None:
            logger.debug("TimeoutChecker: no session store, skipping")
            return []

        paused = await self._sessions.get_paused_sessions()
        actions_taken: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc)

        for session in paused:
            timeout_str = session.get("approval_timeout")
            if not timeout_str:
                continue

            timeout = _parse_datetime(timeout_str)
            if timeout is None or now < timeout:
                continue  # Not expired yet

            # Expired — apply policy
            action = await self._apply_policy(session, now)
            if action:
                actions_taken.append(action)

        if actions_taken:
            logger.info(
                "TimeoutChecker: processed %d expired approvals", len(actions_taken)
            )

        return actions_taken

    async def _apply_policy(self, session: dict, now: datetime) -> dict[str, Any] | None:
        """Apply the timeout policy for an expired session."""
        session_id = session.get("session_id", "")
        build_id = session.get("current_build_id", "")
        user_id = session.get("user_id", "")

        # Get policy from the pending approval or session config
        approval = session.get("pending_approval", {})
        policy = approval.get("timeout_policy", TimeoutPolicy.AUTO_APPROVE_30M)

        if policy == TimeoutPolicy.AUTO_APPROVE_30M:
            return await self._auto_approve(session_id, build_id)

        if policy == TimeoutPolicy.NOTIFY_AND_EXTEND:
            return await self._notify_and_extend(session_id, build_id, user_id, now)

        if policy == TimeoutPolicy.PAUSE_INDEFINITELY:
            return await self._check_session_expiry(session_id, session)

        logger.warning("Unknown timeout policy '%s' for session %s", policy, session_id)
        return None

    async def _auto_approve(self, session_id: str, build_id: str) -> dict[str, Any]:
        """Auto-approve: enqueue resume with approve action."""
        logger.info("Timeout: auto-approving session=%s, build=%s", session_id, build_id)

        if self._enqueuer is not None:
            await self._enqueuer.enqueue_resume(build_id, action="approve")

        return {
            "session_id": session_id,
            "build_id": build_id,
            "action": "auto_approve",
            "policy": TimeoutPolicy.AUTO_APPROVE_30M,
        }

    async def _notify_and_extend(
        self,
        session_id: str,
        build_id: str,
        user_id: str,
        now: datetime,
    ) -> dict[str, Any]:
        """Notify user and extend deadline by 1 hour."""
        new_deadline = now + timedelta(hours=1)
        logger.info(
            "Timeout: notifying user=%s, extending deadline to %s", user_id, new_deadline
        )

        # Send notification
        if self._notifier is not None:
            approval = {}
            if self._sessions is not None:
                sess = await self._sessions.get_session(session_id)
                if sess:
                    approval = sess.get("pending_approval", {})

            await self._notifier.notify_timeout_warning(
                session_id=session_id,
                user_id=user_id,
                checkpoint=approval.get("checkpoint", ""),
                deadline=new_deadline,
            )

        # Extend deadline
        if self._sessions is not None:
            await self._sessions.update_session(
                session_id=session_id,
                approval_timeout=new_deadline.isoformat(),
            )

        return {
            "session_id": session_id,
            "build_id": build_id,
            "action": "notify_and_extend",
            "new_deadline": new_deadline.isoformat(),
            "policy": TimeoutPolicy.NOTIFY_AND_EXTEND,
        }

    async def _check_session_expiry(
        self, session_id: str, session: dict
    ) -> dict[str, Any] | None:
        """For pause_indefinitely: only act if session itself has expired (7 days)."""
        created_str = session.get("created_at")
        if not created_str:
            return None

        created = _parse_datetime(created_str)
        if created is None:
            return None

        now = datetime.now(timezone.utc)
        session_age = now - created

        if session_age > timedelta(days=7):
            logger.info("Timeout: session %s expired (age=%s)", session_id, session_age)
            if self._sessions is not None:
                await self._sessions.update_session(
                    session_id=session_id,
                    status="failed",
                    pending_approval=None,
                )
            return {
                "session_id": session_id,
                "action": "session_expired",
                "age_days": session_age.days,
                "policy": TimeoutPolicy.PAUSE_INDEFINITELY,
            }

        return None  # Still within 7-day window


def _parse_datetime(dt_str: str | datetime) -> datetime | None:
    """Parse a datetime string or return datetime as-is."""
    if isinstance(dt_str, datetime):
        return dt_str
    try:
        # Handle ISO format with or without timezone
        if dt_str.endswith("Z"):
            dt_str = dt_str[:-1] + "+00:00"
        return datetime.fromisoformat(dt_str)
    except (ValueError, AttributeError):
        return None
