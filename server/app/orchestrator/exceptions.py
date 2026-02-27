"""
Orchestrator-Specific Exceptions
=================================

Custom exceptions for better error categorization and debugging.
All exceptions include trace_id for request tracking.
"""

from typing import Optional, Dict, Any


class OrchestratorException(Exception):
    """
    Base exception for orchestrator errors.
    
    All orchestrator exceptions include trace context for debugging.
    """
    
    def __init__(
        self,
        message: str,
        trace_id: str | None = None,
        session_id: str | None = None,
        agent_name: str | None = None,
        retry_count: int = 0,
        recoverable: bool = False,
        error_context: Dict[str, Any] | None = None,
    ):
        self.message = message
        self.trace_id = trace_id
        self.session_id = session_id
        self.agent_name = agent_name
        self.retry_count = retry_count
        self.recoverable = recoverable
        self.error_context = error_context or {}
        super().__init__(message)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert exception to dictionary for logging/API responses."""
        return {
            "error_type": self.__class__.__name__,
            "message": self.message,
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "agent_name": self.agent_name,
            "retry_count": self.retry_count,
            "recoverable": self.recoverable,
            "context": self.error_context,
        }


class AgentExecutionError(OrchestratorException):
    """
    Agent execution failed during graph execution.
    
    This error indicates a failure within an agent's LangGraph execution.
    """
    pass


class AgentTimeoutError(OrchestratorException):
    """
    Agent exceeded its configured timeout.
    
    Timeouts are potentially recoverable if the agent is idempotent.
    """
    
    def __init__(
        self,
        agent_name: str,
        timeout_seconds: int,
        trace_id: str | None = None,
        session_id: str | None = None,
    ):
        message = f"Agent '{agent_name}' timed out after {timeout_seconds}s"
        super().__init__(
            message=message,
            trace_id=trace_id,
            session_id=session_id,
            agent_name=agent_name,
            recoverable=True,  # Timeouts might be recoverable with retry
            error_context={"timeout_seconds": timeout_seconds},
        )


class AgentValidationError(OrchestratorException):
    """
    Agent input validation failed.
    
    This is not recoverable without changing the input.
    """
    
    def __init__(
        self,
        agent_name: str,
        validation_errors: list[str],
        trace_id: str | None = None,
        session_id: str | None = None,
    ):
        message = f"Agent '{agent_name}' validation failed: {'; '.join(validation_errors)}"
        super().__init__(
            message=message,
            trace_id=trace_id,
            session_id=session_id,
            agent_name=agent_name,
            recoverable=False,
            error_context={"validation_errors": validation_errors},
        )


class PipelineConfigError(OrchestratorException):
    """
    Pipeline configuration is invalid.
    
    This indicates a configuration problem, not a runtime error.
    """
    
    def __init__(
        self,
        pipeline_name: str,
        config_error: str,
        trace_id: str | None = None,
        session_id: str | None = None,
    ):
        message = f"Pipeline '{pipeline_name}' config error: {config_error}"
        super().__init__(
            message=message,
            trace_id=trace_id,
            session_id=session_id,
            recoverable=False,
            error_context={"pipeline_name": pipeline_name, "config_error": config_error},
        )


class GraphBuildError(OrchestratorException):
    """
    Failed to build LangGraph from pipeline configuration.
    
    This indicates a structural problem with the pipeline definition.
    """
    
    def __init__(
        self,
        pipeline_name: str,
        build_error: str,
        trace_id: str | None = None,
        session_id: str | None = None,
    ):
        message = f"Failed to build graph for pipeline '{pipeline_name}': {build_error}"
        super().__init__(
            message=message,
            trace_id=trace_id,
            session_id=session_id,
            recoverable=False,
            error_context={"pipeline_name": pipeline_name, "build_error": build_error},
        )


class CheckpointRecoveryError(OrchestratorException):
    """
    Failed to recover from a saved checkpoint.
    
    This may indicate corrupted checkpoint data.
    """
    
    def __init__(
        self,
        agent_name: str,
        checkpoint_error: str,
        trace_id: str | None = None,
        session_id: str | None = None,
    ):
        message = f"Failed to recover checkpoint for '{agent_name}': {checkpoint_error}"
        super().__init__(
            message=message,
            trace_id=trace_id,
            session_id=session_id,
            agent_name=agent_name,
            recoverable=False,
            error_context={"checkpoint_error": checkpoint_error},
        )


class ExternalServiceError(OrchestratorException):
    """
    External service call failed (LLM API, database, etc.).
    
    Often recoverable with retry.
    """
    
    def __init__(
        self,
        service_name: str,
        error_message: str,
        trace_id: str | None = None,
        session_id: str | None = None,
        agent_name: str | None = None,
        status_code: int | None = None,
    ):
        message = f"External service '{service_name}' failed: {error_message}"
        super().__init__(
            message=message,
            trace_id=trace_id,
            session_id=session_id,
            agent_name=agent_name,
            recoverable=True,  # External service errors are often temporary
            error_context={
                "service_name": service_name,
                "status_code": status_code,
            },
        )


class RateLimitError(ExternalServiceError):
    """
    External service rate limit exceeded.
    
    Highly recoverable with exponential backoff.
    """
    
    def __init__(
        self,
        service_name: str,
        retry_after: int | None = None,
        trace_id: str | None = None,
        session_id: str | None = None,
    ):
        message = f"Rate limit exceeded for '{service_name}'"
        if retry_after:
            message += f" - retry after {retry_after}s"
        
        super().__init__(
            service_name=service_name,
            error_message=message,
            trace_id=trace_id,
            session_id=session_id,
        )
        self.retry_after = retry_after
        self.error_context["retry_after"] = retry_after
