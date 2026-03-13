"""
Agent Retry Configuration (Python-based)
=========================================

Configure retry behavior for each agent using Python dictionaries.
This is more familiar to developers and supports IDE autocomplete.

Usage:
    from app.orchestrator.config.retry_config import RETRY_CONFIG
    
    config = RETRY_CONFIG.get("code_analyzer", RETRY_CONFIG["_defaults"])
"""

from typing import Dict, Any, TypedDict
import random


class RetryConfigDict(TypedDict):
    """Type hint for retry configuration."""
    max_retries: int
    retry_delay_seconds: int
    retry_on_timeout: bool
    checkpoint_enabled: bool
    # Exponential backoff settings
    use_exponential_backoff: bool
    backoff_multiplier: float
    max_delay_seconds: int
    jitter: bool


# -----------------------------------------------------------------------------
# Global Defaults
# -----------------------------------------------------------------------------

DEFAULT_RETRY_CONFIG: RetryConfigDict = {
    "max_retries": 2,              # Try up to 2 times after initial failure
    "retry_delay_seconds": 5,      # Base wait time between retries
    "retry_on_timeout": False,     # Don't retry timeouts by default
    "checkpoint_enabled": True,    # Save checkpoints for all agents
    # Exponential backoff defaults
    "use_exponential_backoff": True,   # Use exponential backoff (5s → 10s → 20s)
    "backoff_multiplier": 2.0,          # Multiply delay by 2 each retry
    "max_delay_seconds": 60,            # Cap maximum delay at 60 seconds
    "jitter": True,                     # Add random jitter to prevent thundering herd
}


# -----------------------------------------------------------------------------
# Per-Agent Configuration
# -----------------------------------------------------------------------------

RETRY_CONFIG: Dict[str, RetryConfigDict] = {
    # Internal key for defaults
    "_defaults": DEFAULT_RETRY_CONFIG,
    
    # VibeCoder agents with exponential backoff
    "intent_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 3,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 30,
        "jitter": True,
    },
    
    "architecture_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 5,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 60,
        "jitter": True,
    },
    
    "frontend_agent": {
        "max_retries": 3,
        "retry_delay_seconds": 10,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 120,
        "jitter": True,
    },
    
    "backend_agent": {
        "max_retries": 3,
        "retry_delay_seconds": 10,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 120,
        "jitter": True,
    },
    
    "deploy_agent": {
        "max_retries": 1,            # Deployment is critical - minimal retry
        "retry_delay_seconds": 15,
        "retry_on_timeout": False,
        "checkpoint_enabled": True,
        "use_exponential_backoff": False,  # Fixed delay for deployment
        "backoff_multiplier": 1.0,
        "max_delay_seconds": 15,
        "jitter": False,
    },
    
    "content_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 8,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 60,
        "jitter": True,
    },
    
    "seo_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 5,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 40,
        "jitter": True,
    },
    
    "integration_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 8,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 60,
        "jitter": True,
    },
    
    "review_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 5,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 40,
        "jitter": True,
    },
    
    "audit_agent": {
        "max_retries": 3,
        "retry_delay_seconds": 10,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 120,
        "jitter": True,
    },
    
    "repair_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 8,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
        "use_exponential_backoff": True,
        "backoff_multiplier": 2.0,
        "max_delay_seconds": 60,
        "jitter": True,
    },
}


# -----------------------------------------------------------------------------
# Helper Functions
# -----------------------------------------------------------------------------

def get_retry_config(agent_name: str) -> RetryConfigDict:
    """
    Get retry configuration for an agent.
    
    Returns agent-specific config if available, otherwise returns defaults.
    
    Args:
        agent_name: Name of the agent
        
    Returns:
        Retry configuration dictionary
        
    Example:
        >>> config = get_retry_config("code_analyzer")
        >>> print(config["max_retries"])  # 3
    """
    return RETRY_CONFIG.get(agent_name, DEFAULT_RETRY_CONFIG)


def should_retry(
    agent_name: str,
    current_retry: int,
    timed_out: bool = False
) -> bool:
    """
    Check if an agent should be retried.
    
    Args:
        agent_name: Name of the agent
        current_retry: Current retry attempt (0 = first failure)
        timed_out: Whether the agent timed out
        
    Returns:
        True if agent should be retried
        
    Example:
        >>> should_retry("code_analyzer", current_retry=0, timed_out=False)
        True
        >>> should_retry("deployment_agent", current_retry=0, timed_out=False)
        False  # max_retries=0
    """
    config = get_retry_config(agent_name)
    
    # Check retry limit
    if current_retry >= config["max_retries"]:
        return False
    
    # Check timeout policy
    if timed_out and not config["retry_on_timeout"]:
        return False
    
    return True


def get_retry_delay(agent_name: str, current_retry: int = 0) -> int:
    """
    Get retry delay in seconds for an agent with exponential backoff support.
    
    Args:
        agent_name: Name of the agent
        current_retry: Current retry attempt (0 = first retry, 1 = second, etc.)
        
    Returns:
        Delay in seconds (with exponential backoff if enabled)
        
    Example:
        >>> # With exponential backoff enabled (base=5s, multiplier=2)
        >>> get_retry_delay("frontend_agent", 0)  # 5s
        >>> get_retry_delay("frontend_agent", 1)  # 10s
        >>> get_retry_delay("frontend_agent", 2)  # 20s
        
        >>> # Without exponential backoff
        >>> get_retry_delay("deploy_agent", 0)  # 15s
        >>> get_retry_delay("deploy_agent", 1)  # 15s (fixed)
    """
    config = get_retry_config(agent_name)
    base_delay = config["retry_delay_seconds"]
    
    if not config.get("use_exponential_backoff", True):
        # Fixed delay (no exponential backoff)
        return base_delay
    
    # Calculate exponential backoff: base_delay * (multiplier ^ current_retry)
    multiplier = config.get("backoff_multiplier", 2.0)
    max_delay = config.get("max_delay_seconds", 60)
    use_jitter = config.get("jitter", True)
    
    # Exponential calculation
    delay = base_delay * (multiplier ** current_retry)
    
    # Cap at max_delay
    delay = min(delay, max_delay)
    
    # Add jitter to prevent thundering herd (±20% random variance)
    if use_jitter and delay > 0:
        jitter_range = delay * 0.2  # 20% variance
        jitter = random.uniform(-jitter_range, jitter_range)
        delay = max(1, delay + jitter)  # Ensure at least 1 second
    
    return int(delay)


def is_checkpoint_enabled(agent_name: str) -> bool:
    """
    Check if checkpoints are enabled for an agent.
    
    Args:
        agent_name: Name of the agent
        
    Returns:
        True if checkpoints should be saved
        
    Example:
        >>> is_checkpoint_enabled("api_caller")
        False
    """
    config = get_retry_config(agent_name)
    return config["checkpoint_enabled"]


# -----------------------------------------------------------------------------
# Validation
# -----------------------------------------------------------------------------

def validate_config() -> None:
    """
    Validate all retry configurations.
    
    Raises:
        ValueError: If any configuration is invalid
    """
    for agent_name, config in RETRY_CONFIG.items():
        if agent_name.startswith("_"):
            continue
        
        if config["max_retries"] < 0:
            raise ValueError(
                f"Invalid max_retries for {agent_name}: {config['max_retries']} "
                "(must be >= 0)"
            )
        
        if config["retry_delay_seconds"] < 0:
            raise ValueError(
                f"Invalid retry_delay_seconds for {agent_name}: "
                f"{config['retry_delay_seconds']} (must be >= 0)"
            )


# Validate on import
validate_config()
