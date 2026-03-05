from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import uuid
import logging
import contextvars
import time

# Context variable for correlation ID
correlation_id_var = contextvars.ContextVar("correlation_id", default=None)

# Get logger once at module level
api_logger = logging.getLogger("api")


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Lightweight middleware for request tracking"""

    async def dispatch(self, request: Request, call_next):
        # Generate compact request ID
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        correlation_id_var.set(request_id)

        # Start timer
        start_time = time.time()

        # Process request
        response = await call_next(request)

        # Calculate duration
        duration_ms = (time.time() - start_time) * 1000

        # Log only important requests (skip health checks, static files)
        if not request.url.path.startswith(
            ("/health", "/docs", "/redoc", "/openapi.json")
        ):
            # Use the module-level logger instead of creating new one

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
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )

        # Add request ID to response
        response.headers["X-Request-ID"] = request_id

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
