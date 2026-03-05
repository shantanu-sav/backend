"""
Retry Configuration Manager
============================

Loads and manages retry configuration for orchestrator agents.
Supports both Python-based and YAML-based configuration.

Python-based config is recommended for better IDE support and type safety.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Any

from pydantic import BaseModel, Field
from ..utils.trace import TraceContextLogger

logger = TraceContextLogger(__name__)


class RetryConfig(BaseModel):
    """Retry configuration for a single agent."""
    max_retries: int = Field(default=2, ge=0, description="Maximum retry attempts")
    retry_delay_seconds: int = Field(default=5, ge=0, description="Wait time between retries")
    retry_on_timeout: bool = Field(default=False, description="Whether to retry on timeout")
    checkpoint_enabled: bool = Field(default=True, description="Save checkpoints for this agent")


class RetryConfigManager:
    """
    Manages retry configuration from Python config file.
    
    Provides retry settings for each agent with fallback to defaults.
    Uses retry_config.py for configuration (Python-based, better IDE support).
    """
    
    def __init__(self, use_python_config: bool = True):
        """
        Load retry configuration.
        
        Args:
            use_python_config: Use Python config (retry_config.py) instead of YAML
        """
        self._config: Dict[str, RetryConfig] = {}
        self._defaults = RetryConfig()
        self._use_python = use_python_config
        self._load_config()
    
    def _load_config(self) -> None:
        """Load configuration from Python module."""
        try:
            # Import the Python config
            from .retry_config import (
                RETRY_CONFIG,
                DEFAULT_RETRY_CONFIG,
            )
            
            # Load defaults
            self._defaults = RetryConfig(**DEFAULT_RETRY_CONFIG)
            logger.info(f"Loaded retry defaults: {self._defaults.model_dump()}")
            
            # Load per-agent configs
            for agent_name, agent_config in RETRY_CONFIG.items():
                if agent_name.startswith("_"):  # Skip internal keys
                    continue
                
                try:
                    self._config[agent_name] = RetryConfig(**agent_config)
                    logger.debug(f"Loaded retry config for agent '{agent_name}'")
                except Exception as e:
                    logger.error(f"Invalid retry config for agent '{agent_name}': {e}")
            
            logger.info(
                f"Loaded Python retry config: {len(self._config)} agents configured, "
                f"defaults: max_retries={self._defaults.max_retries}"
            )
        
        except Exception as e:
            logger.error(f"Failed to load Python retry config: {e}")
            logger.info("Using default retry configuration")
    
    def get_config(self, agent_name: str) -> RetryConfig:
        """
        Get retry configuration for an agent.
        
        Returns agent-specific config if available, otherwise returns defaults.
        
        Args:
            agent_name: Name of the agent
            
        Returns:
            RetryConfig for the agent
        """
        return self._config.get(agent_name, self._defaults)
    
    def should_retry(self, agent_name: str, current_retry: int, timed_out: bool = False) -> bool:
        """
        Check if an agent should be retried.
        
        Args:
            agent_name: Name of the agent
            current_retry: Current retry attempt (0 = first failure)
            timed_out: Whether the agent timed out
            
        Returns:
            True if agent should be retried
        """
        config = self.get_config(agent_name)
        
        # Check retry limit
        if current_retry >= config.max_retries:
            return False
        
        # Check timeout policy
        if timed_out and not config.retry_on_timeout:
            return False
        
        return True
    
    def get_retry_delay(self, agent_name: str, current_retry: int = 0) -> int:
        """
        Get retry delay in seconds for an agent (with exponential backoff support).
        
        Args:
            agent_name: Name of the agent
            current_retry: Current retry attempt (0 = first retry, 1 = second, etc.)
            
        Returns:
            Delay in seconds (calculated with exponential backoff if enabled)
        """
        from .retry_config import get_retry_delay
        return get_retry_delay(agent_name, current_retry)
    
    def is_checkpoint_enabled(self, agent_name: str) -> bool:
        """Check if checkpoints are enabled for an agent."""
        return self.get_config(agent_name).checkpoint_enabled
    
    def reload(self) -> None:
        """
        Reload configuration (for hot-reloading).
        
        Note: Python module reloading requires importlib.reload()
        """
        import importlib
        from . import retry_config as config_module
        
        try:
            importlib.reload(config_module)
            self._config.clear()
            self._defaults = RetryConfig()
            self._load_config()
            logger.info("Retry configuration reloaded successfully")
        except Exception as e:
            logger.error(f"Failed to reload retry config: {e}")


# Global singleton instance
_retry_config_manager: RetryConfigManager | None = None


def get_retry_config_manager() -> RetryConfigManager:
    """Get the global retry config manager singleton."""
    global _retry_config_manager
    if _retry_config_manager is None:
        _retry_config_manager = RetryConfigManager()
    return _retry_config_manager
