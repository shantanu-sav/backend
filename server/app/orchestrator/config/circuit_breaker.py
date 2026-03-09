"""
Circuit Breaker Pattern for Agent Resilience
=============================================

Implements circuit breaker pattern to prevent cascading failures.

Circuit breaker has three states:
- CLOSED: Normal operation, requests pass through
- OPEN: Failure threshold exceeded, requests fail fast
- HALF_OPEN: Testing if service recovered, limited requests allowed

When an agent fails repeatedly, the circuit breaker trips to OPEN state,
preventing further attempts until a recovery timeout passes.

Usage:
    from app.orchestrator.config.circuit_breaker import get_circuit_breaker_manager
    
    breaker_mgr = get_circuit_breaker_manager()
    
    # Check before executing agent
    if breaker_mgr.is_open("frontend_agent"):
        raise CircuitBreakerOpenError("frontend_agent")
    
    try:
        result = await agent.execute()
        breaker_mgr.record_success("frontend_agent")
    except Exception as e:
        breaker_mgr.record_failure("frontend_agent")
        raise
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Optional

from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class CircuitState(str, Enum):
    """Circuit breaker states."""
    CLOSED = "closed"           # Normal operation
    OPEN = "open"               # Failing, reject all requests
    HALF_OPEN = "half_open"     # Testing recovery


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker."""
    failure_threshold: int = 5          # Failures before opening circuit
    success_threshold: int = 2          # Successes in HALF_OPEN to close circuit
    timeout_seconds: int = 60           # Time before attempting recovery
    enabled: bool = True                # Global enable/disable


@dataclass
class CircuitBreakerState:
    """Runtime state of a circuit breaker."""
    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    success_count: int = 0
    last_failure_time: float = 0.0
    opened_at: float = 0.0
    half_open_calls: int = 0


class CircuitBreaker:
    """
    Circuit breaker for a single agent.
    
    Tracks failures and automatically opens circuit when threshold is exceeded.
    """
    
    def __init__(
        self,
        agent_name: str,
        config: CircuitBreakerConfig | None = None,
    ):
        self.agent_name = agent_name
        self.config = config or CircuitBreakerConfig()
        self._state = CircuitBreakerState()
        self._lock = False  # Simple lock for state updates
    
    @property
    def state(self) -> CircuitState:
        """Get current circuit state."""
        self._check_timeout()
        return self._state.state
    
    @property
    def is_open(self) -> bool:
        """Check if circuit is open (failing)."""
        return self.state == CircuitState.OPEN
    
    @property
    def is_closed(self) -> bool:
        """Check if circuit is closed (normal operation)."""
        return self.state == CircuitState.CLOSED
    
    @property
    def is_half_open(self) -> bool:
        """Check if circuit is half-open (testing recovery)."""
        return self.state == CircuitState.HALF_OPEN
    
    def can_execute(self) -> bool:
        """
        Check if agent execution is allowed.
        
        Returns:
            True if execution should proceed, False if should fail fast
        """
        if not self.config.enabled:
            return True
        
        current_state = self.state
        
        if current_state == CircuitState.CLOSED:
            return True
        
        if current_state == CircuitState.OPEN:
            return False
        
        if current_state == CircuitState.HALF_OPEN:
            # Allow limited calls in half-open state
            self._state.half_open_calls += 1
            return True
        
        return False
    
    def record_success(self) -> None:
        """Record successful agent execution."""
        if not self.config.enabled:
            return
        
        if self._state.state == CircuitState.HALF_OPEN:
            self._state.success_count += 1
            logger.info(
                f"Circuit breaker success in HALF_OPEN state",
                extra={
                    "agent": self.agent_name,
                    "success_count": self._state.success_count,
                    "threshold": self.config.success_threshold,
                }
            )
            
            # Close circuit if enough successes
            if self._state.success_count >= self.config.success_threshold:
                self._transition_to_closed()
        
        elif self._state.state == CircuitState.CLOSED:
            # Reset failure count on success
            self._state.failure_count = 0
    
    def record_failure(self, error: Exception | None = None) -> None:
        """Record failed agent execution."""
        if not self.config.enabled:
            return
        
        self._state.failure_count += 1
        self._state.last_failure_time = time.time()
        
        error_msg = str(error) if error else "Unknown error"
        
        if self._state.state == CircuitState.HALF_OPEN:
            # Failure in half-open → back to open
            logger.warning(
                f"Circuit breaker failure in HALF_OPEN, reopening circuit",
                extra={
                    "agent": self.agent_name,
                    "error": error_msg,
                }
            )
            self._transition_to_open()
        
        elif self._state.state == CircuitState.CLOSED:
            # Check if should open circuit
            if self._state.failure_count >= self.config.failure_threshold:
                logger.error(
                    f"Circuit breaker threshold exceeded, opening circuit",
                    extra={
                        "agent": self.agent_name,
                        "failures": self._state.failure_count,
                        "threshold": self.config.failure_threshold,
                        "error": error_msg,
                    }
                )
                self._transition_to_open()
            else:
                logger.warning(
                    f"Circuit breaker failure recorded",
                    extra={
                        "agent": self.agent_name,
                        "failures": f"{self._state.failure_count}/{self.config.failure_threshold}",
                        "error": error_msg,
                    }
                )
    
    def reset(self) -> None:
        """Manually reset circuit breaker to closed state."""
        logger.info(f"Circuit breaker manually reset", extra={"agent": self.agent_name})
        self._state = CircuitBreakerState()
    
    def get_stats(self) -> Dict:
        """Get circuit breaker statistics."""
        return {
            "agent_name": self.agent_name,
            "state": self._state.state.value,
            "failure_count": self._state.failure_count,
            "success_count": self._state.success_count,
            "last_failure_time": self._state.last_failure_time,
            "opened_at": self._state.opened_at,
            "config": {
                "failure_threshold": self.config.failure_threshold,
                "success_threshold": self.config.success_threshold,
                "timeout_seconds": self.config.timeout_seconds,
                "enabled": self.config.enabled,
            },
        }
    
    # -------------------------------------------------------------------------
    # Internal state transitions
    # -------------------------------------------------------------------------
    
    def _transition_to_open(self) -> None:
        """Transition circuit to OPEN state."""
        self._state.state = CircuitState.OPEN
        self._state.opened_at = time.time()
        self._state.success_count = 0
    
    def _transition_to_half_open(self) -> None:
        """Transition circuit to HALF_OPEN state."""
        logger.info(
            f"Circuit breaker entering HALF_OPEN state (testing recovery)",
            extra={"agent": self.agent_name}
        )
        self._state.state = CircuitState.HALF_OPEN
        self._state.success_count = 0
        self._state.failure_count = 0
        self._state.half_open_calls = 0
    
    def _transition_to_closed(self) -> None:
        """Transition circuit to CLOSED state."""
        logger.info(
            f"Circuit breaker closing (service recovered)",
            extra={"agent": self.agent_name}
        )
        self._state.state = CircuitState.CLOSED
        self._state.failure_count = 0
        self._state.success_count = 0
        self._state.half_open_calls = 0
    
    def _check_timeout(self) -> None:
        """Check if circuit should transition from OPEN to HALF_OPEN."""
        if self._state.state != CircuitState.OPEN:
            return
        
        time_since_opened = time.time() - self._state.opened_at
        
        if time_since_opened >= self.config.timeout_seconds:
            self._transition_to_half_open()


class CircuitBreakerManager:
    """
    Manages circuit breakers for all agents.
    
    Maintains one circuit breaker instance per agent.
    """
    
    def __init__(self, default_config: CircuitBreakerConfig | None = None):
        self._breakers: Dict[str, CircuitBreaker] = {}
        self._default_config = default_config or CircuitBreakerConfig()
        self._agent_configs: Dict[str, CircuitBreakerConfig] = {}
    
    def configure_agent(
        self,
        agent_name: str,
        failure_threshold: int | None = None,
        success_threshold: int | None = None,
        timeout_seconds: int | None = None,
        enabled: bool | None = None,
    ) -> None:
        """
        Configure circuit breaker for a specific agent.
        
        Args:
            agent_name: Name of the agent
            failure_threshold: Failures before opening circuit
            success_threshold: Successes in HALF_OPEN to close
            timeout_seconds: Time before attempting recovery
            enabled: Enable/disable circuit breaker for this agent
        """
        config = CircuitBreakerConfig(
            failure_threshold=failure_threshold or self._default_config.failure_threshold,
            success_threshold=success_threshold or self._default_config.success_threshold,
            timeout_seconds=timeout_seconds or self._default_config.timeout_seconds,
            enabled=enabled if enabled is not None else self._default_config.enabled,
        )
        self._agent_configs[agent_name] = config
        
        # Update existing breaker if present
        if agent_name in self._breakers:
            self._breakers[agent_name].config = config
    
    def get_breaker(self, agent_name: str) -> CircuitBreaker:
        """Get or create circuit breaker for an agent."""
        if agent_name not in self._breakers:
            config = self._agent_configs.get(agent_name, self._default_config)
            self._breakers[agent_name] = CircuitBreaker(agent_name, config)
        return self._breakers[agent_name]
    
    def is_open(self, agent_name: str) -> bool:
        """Check if agent's circuit is open."""
        return self.get_breaker(agent_name).is_open
    
    def can_execute(self, agent_name: str) -> bool:
        """Check if agent execution is allowed."""
        return self.get_breaker(agent_name).can_execute()
    
    def record_success(self, agent_name: str) -> None:
        """Record successful execution for agent."""
        self.get_breaker(agent_name).record_success()
    
    def record_failure(self, agent_name: str, error: Exception | None = None) -> None:
        """Record failed execution for agent."""
        self.get_breaker(agent_name).record_failure(error)
    
    def reset(self, agent_name: str) -> None:
        """Reset circuit breaker for an agent."""
        if agent_name in self._breakers:
            self._breakers[agent_name].reset()
    
    def reset_all(self) -> None:
        """Reset all circuit breakers."""
        for breaker in self._breakers.values():
            breaker.reset()
    
    def get_all_stats(self) -> Dict[str, Dict]:
        """Get statistics for all circuit breakers."""
        return {
            name: breaker.get_stats()
            for name, breaker in self._breakers.items()
        }


# -----------------------------------------------------------------------------
# Global singleton instance
# -----------------------------------------------------------------------------

_circuit_breaker_manager: CircuitBreakerManager | None = None


def get_circuit_breaker_manager() -> CircuitBreakerManager:
    """Get the global circuit breaker manager singleton."""
    global _circuit_breaker_manager
    if _circuit_breaker_manager is None:
        _circuit_breaker_manager = CircuitBreakerManager()
        
        # Configure VibeCoder agents with sensible defaults
        _circuit_breaker_manager.configure_agent(
            "frontend_agent",
            failure_threshold=4,
            timeout_seconds=120,
        )
        _circuit_breaker_manager.configure_agent(
            "backend_agent",
            failure_threshold=4,
            timeout_seconds=120,
        )
        _circuit_breaker_manager.configure_agent(
            "deploy_agent",
            failure_threshold=2,  # More sensitive for deployment
            timeout_seconds=180,
        )
        _circuit_breaker_manager.configure_agent(
            "content_agent",
            failure_threshold=5,
            timeout_seconds=90,
        )
        # Other agents use default config (5 failures, 60s timeout)
        
    return _circuit_breaker_manager


class CircuitBreakerOpenError(Exception):
    """
    Exception raised when circuit breaker is open.
    
    This indicates the agent is in a failing state and requests
    should fail fast instead of attempting execution.
    """
    
    def __init__(self, agent_name: str):
        self.agent_name = agent_name
        super().__init__(
            f"Circuit breaker is OPEN for agent '{agent_name}' - "
            f"failing fast to prevent cascading failures"
        )
