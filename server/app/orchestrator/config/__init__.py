"""
Orchestrator Configuration
===========================

Configuration management for retry policies, checkpoints, and orchestrator settings.

Supports Python-based configuration (recommended) for better IDE support.
"""

from .retry_manager import (
    RetryConfig,
    RetryConfigManager,
    get_retry_config_manager,
)

# Python-based config functions (recommended - better IDE support)
from .retry_config import (
    RETRY_CONFIG,
    DEFAULT_RETRY_CONFIG,
    get_retry_config,
    should_retry,
    get_retry_delay,
    is_checkpoint_enabled,
)

__all__ = [
    # Manager class
    "RetryConfig",
    "RetryConfigManager",
    "get_retry_config_manager",
    
    # Python config (recommended)
    "RETRY_CONFIG",
    "DEFAULT_RETRY_CONFIG",
    "get_retry_config",
    "should_retry",
    "get_retry_delay",
    "is_checkpoint_enabled",
]
