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


class RetryConfigDict(TypedDict):
    """Type hint for retry configuration."""
    max_retries: int
    retry_delay_seconds: int
    retry_on_timeout: bool
    checkpoint_enabled: bool


# -----------------------------------------------------------------------------
# Global Defaults
# -----------------------------------------------------------------------------

DEFAULT_RETRY_CONFIG: RetryConfigDict = {
    "max_retries": 2,              # Try up to 2 times after initial failure
    "retry_delay_seconds": 5,      # Wait 5 seconds between retries
    "retry_on_timeout": False,     # Don't retry timeouts by default
    "checkpoint_enabled": True,    # Save checkpoints for all agents
}


# -----------------------------------------------------------------------------
# Per-Agent Configuration
# -----------------------------------------------------------------------------

RETRY_CONFIG: Dict[str, RetryConfigDict] = {
    # Internal key for defaults
    "_defaults": DEFAULT_RETRY_CONFIG,
    
    # Example: Code analysis agent with aggressive retry
    "code_analyzer": {
        "max_retries": 3,
        "retry_delay_seconds": 10,
        "retry_on_timeout": True,    # Retry even on timeout (might be large codebase)
        "checkpoint_enabled": True,
    },
    
    # Example: File modification with cautious retry
    "file_modifier": {
        "max_retries": 1,
        "retry_delay_seconds": 5,
        "retry_on_timeout": False,   # Don't retry timeout (might be stuck)
        "checkpoint_enabled": True,
    },
    
    # Example: Critical deployment agent - no auto-retry
    "deployment_agent": {
        "max_retries": 0,            # No automatic retry
        "retry_delay_seconds": 0,
        "retry_on_timeout": False,
        "checkpoint_enabled": True,  # But save checkpoint for manual intervention
    },
    
    # Example: API caller with exponential-like delay
    "api_caller": {
        "max_retries": 3,
        "retry_delay_seconds": 15,   # Longer delay for API rate limits
        "retry_on_timeout": True,
        "checkpoint_enabled": False, # No checkpoint needed for API calls
    },
    
    # Example: Database operations
    "database_agent": {
        "max_retries": 2,
        "retry_delay_seconds": 3,
        "retry_on_timeout": True,
        "checkpoint_enabled": True,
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


def get_retry_delay(agent_name: str) -> int:
    """
    Get retry delay in seconds for an agent.
    
    Args:
        agent_name: Name of the agent
        
    Returns:
        Delay in seconds
        
    Example:
        >>> get_retry_delay("code_analyzer")
        10
    """
    config = get_retry_config(agent_name)
    return config["retry_delay_seconds"]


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
