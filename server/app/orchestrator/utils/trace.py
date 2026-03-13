"""
Trace ID Management for Orchestrator
=====================================

Generates and manages trace IDs for request tracking across the entire
orchestration pipeline.

A trace ID allows you to:
- Track a single request through all agents and services
- Correlate logs across distributed components
- Debug issues by filtering logs by trace_id
- Monitor request flow and performance

Trace ID Format: trc_<timestamp>_<random>
Example: trc_1709000000_a1b2c3d4

Note: Trace IDs use the 'trc_' prefix to distinguish from session IDs ('orch_').

Usage::

    from app.orchestrator.utils.trace import generate_trace_id, get_trace_context
    
    # Generate new trace ID
    trace_id = generate_trace_id()
    
    # Create trace context
    context = get_trace_context(trace_id)
    
    # In logs
    logger.info("Starting agent", extra=context)
"""

import time
import uuid
from contextvars import ContextVar
from typing import Dict, Any, Optional
import logging

logger = logging.getLogger(__name__)

# Context variable to store trace ID in async context
_trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)
_session_id_var: ContextVar[str | None] = ContextVar("session_id", default=None)


def generate_trace_id(prefix: str = "trc") -> str:
    """
    Generate a unique trace ID for orchestration request.
    
    Format: {prefix}_{timestamp}_{uuid}
    Example: trc_1709000000_a1b2c3d4
    
    Args:
        prefix: Prefix for the trace ID (default: "trc")
    
    Returns:
        Unique trace ID string
    """
    timestamp = int(time.time())
    unique_id = uuid.uuid4().hex[:8]  # Short UUID
    trace_id = f"{prefix}_{timestamp}_{unique_id}"
    
    logger.debug(f"Generated trace ID: {trace_id}")
    return trace_id


def set_trace_context(trace_id: str, session_id: str | None = None) -> None:
    """
    Set trace ID and session ID in async context.
    
    This makes the trace ID available to all async code in the same context
    without explicitly passing it around.
    
    Args:
        trace_id: The trace ID to set
        session_id: Optional session ID
    """
    _trace_id_var.set(trace_id)
    if session_id:
        _session_id_var.set(session_id)


def get_trace_id() -> str | None:
    """
    Get current trace ID from async context.
    
    Returns:
        Current trace ID or None if not set
    """
    return _trace_id_var.get()


def get_session_id() -> str | None:
    """
    Get current session ID from async context.
    
    Returns:
        Current session ID or None if not set
    """
    return _session_id_var.get()


def get_trace_context(
    trace_id: str | None = None,
    session_id: str | None = None,
    **extra: Any
) -> Dict[str, Any]:
    """
    Get trace context dictionary for logging and tracking.
    
    This dictionary should be included in:
    - Log statements (as `extra` parameter)
    - SSE events (as part of data)
    - Database records (as metadata)
    - Error responses
    
    Args:
        trace_id: Explicit trace ID (uses context if not provided)
        session_id: Explicit session ID (uses context if not provided)
        **extra: Additional context fields
    
    Returns:
        Dictionary with trace_id, session_id, and extra fields
    
    Example::
    
        logger.info("Agent started", extra=get_trace_context(agent="architecture"))
        # Logs: Agent started | trace_id=trc_123_abc | session_id=orch_456 | agent=architecture
    """
    context = {
        "trace_id": trace_id or _trace_id_var.get(),
        "session_id": session_id or _session_id_var.get(),
    }
    
    # Add extra fields
    context.update(extra)
    
    # Remove None values
    return {k: v for k, v in context.items() if v is not None}


def clear_trace_context() -> None:
    """
    Clear trace context from async context.
    
    Should be called at the end of request processing.
    """
    _trace_id_var.set(None)
    _session_id_var.set(None)


class TraceContextLogger:
    """
    Logger wrapper that automatically includes trace context in all log calls.
    
    Usage::
    
        from app.orchestrator.utils.trace import TraceContextLogger
        
        logger = TraceContextLogger(__name__)
        logger.info("Processing request")  # Automatically includes trace_id
    """
    
    def __init__(self, name: str):
        self.logger = logging.getLogger(name)
    
    def _add_context(self, extra: Dict[str, Any] | None) -> Dict[str, Any]:
        """Add trace context to extra fields."""
        context = get_trace_context()
        if extra:
            context.update(extra)
        return context
    
    def debug(self, msg: str, *args, extra: Dict[str, Any] | None = None, **kwargs):
        self.logger.debug(msg, *args, extra=self._add_context(extra), **kwargs)
    
    def info(self, msg: str, *args, extra: Dict[str, Any] | None = None, **kwargs):
        self.logger.info(msg, *args, extra=self._add_context(extra), **kwargs)
    
    def warning(self, msg: str, *args, extra: Dict[str, Any] | None = None, **kwargs):
        self.logger.warning(msg, *args, extra=self._add_context(extra), **kwargs)
    
    def error(self, msg: str, *args, extra: Dict[str, Any] | None = None, **kwargs):
        self.logger.error(msg, *args, extra=self._add_context(extra), **kwargs)
    
    def critical(self, msg: str, *args, extra: Dict[str, Any] | None = None, **kwargs):
        self.logger.critical(msg, *args, extra=self._add_context(extra), **kwargs)
    
    def exception(self, msg: str, *args, extra: Dict[str, Any] | None = None, **kwargs):
        self.logger.exception(msg, *args, extra=self._add_context(extra), **kwargs)
