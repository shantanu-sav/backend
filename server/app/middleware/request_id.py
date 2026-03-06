from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import uuid
import logging
import contextvars
import time

from app.orchestrator.utils.trace import (
            generate_trace_id,
            set_trace_context,
            clear_trace_context,
        )
# Context variable for correlation ID
correlation_id_var = contextvars.ContextVar("correlation_id", default=None)

# Get logger once at module level
api_logger = logging.getLogger("api")


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Lightweight middleware for request tracking.

    Generates *both* a ``request_id`` (UUID, returned in response header)
    and a ``trace_id`` (``trc_<ts>_<hex>``, propagated through the orchestrator
    pipeline via ContextVar).

    Downstream code reads the trace_id with::

        from app.orchestrator.utils.trace import get_trace_id
        tid = get_trace_id()
    """

    async def dispatch(self, request: Request, call_next):
        # ---- request_id (UUID) ----
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        correlation_id_var.set(request_id)

        # ---- trace_id (trc_<ts>_<hex>) ----
        # Accept from header (useful for cross-service tracing) or generate.


        trace_id = request.headers.get("X-Trace-ID") or generate_trace_id()
        request.state.trace_id = trace_id
        set_trace_context(trace_id=trace_id)

        # Start timer
        start_time = time.time()

        try:
            # Process request
            response = await call_next(request)
        finally:
            # Always clear context so it doesn't leak across requests
            clear_trace_context()

        # Calculate duration
        duration_ms = (time.time() - start_time) * 1000

        # Log only important requests (skip health checks, static files)
        if not request.url.path.startswith(
            ("/health", "/docs", "/redoc", "/openapi.json")
        ):
            # Log based on status code
            if response.status_code >= 500:
                log_level = logging.ERROR
            elif response.status_code >= 400:
                log_level = logging.WARNING
            else:
                log_level = logging.INFO

            api_logger.log(
                log_level,
                f"{request.method} {request.url.path} -> {response.status_code}",
                extra={
                    "correlation_id": request_id,
                    "trace_id": trace_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )

        # Add tracking IDs to response
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = trace_id

        return response


class LoggingContextFilter(logging.Filter):
    """Filter to add correlation ID and trace context to log records."""

    def filter(self, record):
        record.correlation_id = correlation_id_var.get()

        # Inject trace_id / session_id from orchestrator context vars
        # (set by set_trace_context() at the start of each pipeline run)
        if not getattr(record, "trace_id", None):
            try:
                from app.orchestrator.utils.trace import get_trace_id, get_session_id
                record.trace_id = get_trace_id()
                if not getattr(record, "session_id", None):
                    record.session_id = get_session_id()
            except Exception:
                record.trace_id = None
        return True
