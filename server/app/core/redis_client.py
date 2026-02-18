"""
Redis client configuration for session management, streaming, and ARQ integration.

This module provides:
- Async Redis client for Stream and Pub/Sub operations
- Connection pooling for performance
- ARQ integration for background jobs
- Circuit breaker pattern for fault tolerance
- Health monitoring and retry logic
"""
import logging
import time
import asyncio
from typing import Optional, Dict, Any, Callable
from enum import Enum
import redis.asyncio as redis
from redis.exceptions import (
    ConnectionError,
    TimeoutError,
    BusyLoadingError
)
from urllib.parse import urlparse
from app.core.constants import REDIS_PORT, REDIS_DB, REDIS_MAX_CONNECTIONS
from app.core.config import settings
from arq import create_pool
from arq.connections import RedisSettings

logger = logging.getLogger(__name__)


class CircuitState(Enum):
    """Circuit breaker states"""
    CLOSED = "closed"      # Normal operation
    OPEN = "open"          # Failing, reject requests
    HALF_OPEN = "half_open"  # Testing recovery


class CircuitBreaker:
    """
    Lightweight circuit breaker for Redis operations.
    
    Prevents cascading failures by fast-failing when Redis is down.
    ~0.1ms overhead per operation.
    """
    
    def __init__(
        self,
        failure_threshold: int = 15,
        recovery_timeout: float = 15.0,
        success_threshold: int = 2
    ):
        """
        Args:
            failure_threshold: Consecutive failures before opening circuit (raised to 15 for concurrency)
            recovery_timeout: Seconds to wait before testing recovery (reduced to 15 for faster recovery)
            success_threshold: Successes needed in half-open to close circuit
        """
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.success_threshold = success_threshold
        
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = 0.0
    
    def call(self, func: Callable, *args, **kwargs):
        """
        Execute function with circuit breaker protection.
        
        Raises:
            Exception: If circuit is OPEN or function fails
        """
        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                logger.info("Circuit breaker entering HALF_OPEN state")
                self.state = CircuitState.HALF_OPEN
                self.success_count = 0
            else:
                raise Exception(
                    f"Circuit breaker is OPEN. Redis unavailable. "
                    f"Retry in {self.recovery_timeout - (time.time() - self.last_failure_time):.1f}s"
                )
        
        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise
    
    async def call_async(self, func: Callable, *args, **kwargs):
        """Async version of call()"""
        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                logger.info("Circuit breaker entering HALF_OPEN state")
                self.state = CircuitState.HALF_OPEN
                self.success_count = 0
            else:
                raise Exception(
                    f"Circuit breaker is OPEN. Redis unavailable. "
                    f"Retry in {self.recovery_timeout - (time.time() - self.last_failure_time):.1f}s"
                )
        
        try:
            result = await func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise
    
    def _on_success(self):
        """Handle successful operation"""
        self.failure_count = 0
        
        if self.state == CircuitState.HALF_OPEN:
            self.success_count += 1
            if self.success_count >= self.success_threshold:
                logger.info("Circuit breaker closing after successful recovery")
                self.state = CircuitState.CLOSED
                self.success_count = 0
    
    def _on_failure(self):
        """Handle failed operation"""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.state == CircuitState.HALF_OPEN:
            logger.warning("Circuit breaker reopening - recovery failed")
            self.state = CircuitState.OPEN
        elif self.failure_count >= self.failure_threshold:
            logger.error(
                f"Circuit breaker opening after {self.failure_count} consecutive failures"
            )
            self.state = CircuitState.OPEN
    
    def reset(self):
        """Reset circuit breaker (for testing/manual recovery)"""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
    
    def get_status(self) -> Dict[str, Any]:
        """Get current circuit breaker status"""
        return {
            "state": self.state.value,
            "failure_count": self.failure_count,
            "success_count": self.success_count,
            "time_since_last_failure": time.time() - self.last_failure_time if self.last_failure_time > 0 else None
        }


class RedisClient:
    """
    Singleton Redis client with fault tolerance.
    
    Features:
    - Connection pooling for performance
    - Circuit breaker for fault tolerance
    - Smart retry logic for transient errors
    - Health monitoring with metrics
    """
    
    _instance: Optional['RedisClient'] = None
    _redis: Optional[redis.Redis] = None
    _arq_pool: Optional[Any] = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._circuit_breaker = CircuitBreaker()
            cls._instance._health_cache = None
            cls._instance._health_cache_time = 0.0
            cls._instance._health_cache_ttl = 10.0  # Cache health for 10s
            cls._instance._success_count = 0
            cls._instance._failure_count = 0
            cls._instance._last_health_check = 0.0  # Track last connection check
            cls._instance._health_check_interval = 3.0  # Check every 3 seconds (balanced)
            cls._instance._consecutive_successes = 0  # Track operation health
        return cls._instance
    
    async def initialize(self, force_reconnect: bool = False):
        """Initialize Redis connection pool
        
        Args:
            force_reconnect: If True, close existing connection and create new one
        """
        if self._redis is not None and not force_reconnect:
            return  # Already initialized
        
        # Close existing connection if reconnecting
        if force_reconnect and self._redis is not None:
            try:
                await self._redis.close()
                logger.info("🔄 Closed existing Redis connection for reconnect")
            except Exception as e:
                logger.warning(f"Error closing existing connection: {e}")
            self._redis = None
        
        redis_url = settings.redis_url
        logger.info(f"🔧 Redis Client Config: Using REDIS_URL={redis_url}")
        
        # Create async Redis client with connection pool
        self._redis = await redis.from_url(
            redis_url,
            encoding="utf-8",
            decode_responses=True,
            max_connections=REDIS_MAX_CONNECTIONS,  # Use constant (100) - needed for concurrent SSE pub/sub connections
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        
        logger.info(f"✅ Redis client initialized from URL")
        
        # Test connection and reset circuit breaker on success
        try:
            await self.check_health()
            # Reset circuit breaker after successful reconnection
            if force_reconnect:
                self._circuit_breaker.reset()
                logger.info("✅ Circuit breaker reset after successful reconnection")
        except Exception as e:
            logger.warning(f"Initial health check failed: {e}")
    
    async def check_health(self) -> Dict[str, Any]:
        """
        Check Redis health with caching.
        
        Returns:
            Dict with health status, metrics, and circuit breaker state
        """
        # Return cached health if recent
        if self._health_cache and (time.time() - self._health_cache_time) < self._health_cache_ttl:
            return self._health_cache
        
        health_status = {
            "healthy": False,
            "latency_ms": None,
            "circuit_breaker": self._circuit_breaker.get_status(),
            "success_count": self._success_count,
            "failure_count": self._failure_count
        }
        
        try:
            start_time = time.time()
            await self._redis.ping()
            latency = (time.time() - start_time) * 1000
            
            health_status["healthy"] = True
            health_status["latency_ms"] = round(latency, 2)
            
            logger.debug(f"Redis health check OK - {latency:.2f}ms")
        except Exception as e:
            health_status["error"] = str(e)
            logger.error(f"Redis health check failed: {e}")
        
        # Cache result
        self._health_cache = health_status
        self._health_cache_time = time.time()
        
        return health_status
    
    async def execute_with_retry(
        self,
        operation: Callable,
        *args,
        max_retries: int = 3,
        **kwargs
    ) -> Any:
        """
        Execute Redis operation with circuit breaker and smart retry.
        
        Args:
            operation: Async function to execute
            max_retries: Maximum retry attempts (default: 3)
            
        Returns:
            Operation result
            
        Raises:
            Exception: If all retries fail or circuit is open
        """
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                # Execute with circuit breaker protection
                result = await self._circuit_breaker.call_async(operation, *args, **kwargs)
                self._success_count += 1
                return result
                
            except Exception as e:
                last_exception = e
                self._failure_count += 1
                
                # Don't retry on non-transient errors
                if not self._is_transient_error(e):
                    logger.error(f"Non-transient error, failing fast: {e}")
                    raise
                
                # Don't retry if circuit is open
                if self._circuit_breaker.state == CircuitState.OPEN:
                    logger.error(f"Circuit breaker is OPEN, not retrying")
                    raise
                
                # Calculate backoff
                if attempt < max_retries - 1:
                    backoff = 0.1 * (2 ** attempt)  # 0.1s, 0.2s, 0.4s
                    logger.warning(
                        f"Redis operation failed (attempt {attempt + 1}/{max_retries}): {e}. "
                        f"Retrying in {backoff}s..."
                    )
                    await asyncio.sleep(backoff)
                else:
                    logger.error(f"Redis operation failed after {max_retries} attempts: {e}")
        
        if last_exception is not None:
            raise last_exception
        else:
            raise RuntimeError("Redis operation failed, but no exception was captured.")
    
    def _is_transient_error(self, error: Exception) -> bool:
        """
        Determine if error is transient (worth retrying).
        
        Transient errors:
        - ConnectionError (network issues)
        - TimeoutError (slow network)
        - BusyLoadingError (Redis loading data)
        
        Non-transient errors (fail fast):
        - AuthenticationError (config issue)
        - ResponseError (bad command)
        """
        transient_types = (
            ConnectionError,
            TimeoutError,
            BusyLoadingError,
            asyncio.TimeoutError
        )
        return isinstance(error, transient_types)
    
    def get_circuit_status(self) -> Dict[str, Any]:
        """Get current circuit breaker status"""
        return self._circuit_breaker.get_status()
    
    def reset_circuit_breaker(self):
        """Reset circuit breaker (for testing/manual recovery)"""
        self._circuit_breaker.reset()
        logger.info("Circuit breaker manually reset")

    
    async def initialize_arq(self):
        """Initialize ARQ connection pool for job enqueuing"""
        if self._arq_pool is not None:
            return  # Already initialized
        
        # Parse REDIS_URL for ARQ RedisSettings
        redis_config = parse_redis_url(settings.redis_url)
        
        logger.info(f"🔧 ARQ Redis Config: host={redis_config['host']}, port={redis_config['port']}, db={redis_config['database']}")
        
        # Create ARQ Redis pool
        self._arq_pool = await create_pool(
            RedisSettings(**redis_config)
        )
        
        logger.info(f"✅ ARQ pool initialized: {redis_config['host']}:{redis_config['port']}")
    
    @property
    def redis(self) -> redis.Redis:
        """Get Redis client instance"""
        if self._redis is None:
            raise RuntimeError("Redis client not initialized. Call initialize() first.")
        return self._redis
    
    async def ensure_connection(self) -> bool:
        """Ensure Redis connection is alive, reconnect if needed.
        
        HYBRID APPROACH - Balanced reliability and performance:
        - Uses 3-second cached health status (faster than every-request ping)
        - Circuit breaker provides immediate failure detection
        - Failed operations trigger immediate recheck
        
        Fast path conditions (skips ping):
        - Connection verified within last 3 seconds
        - Circuit breaker is CLOSED (no recent failures)
        - At least 5 consecutive successful operations
        
        Returns:
            bool: True if connection is healthy, False otherwise
        """
        current_time = time.time()
        
        # FAST PATH: Connection recently verified, circuit breaker healthy, and stable operations
        # Reduces overhead while maintaining quick failure detection (3s max delay)
        if (
            self._redis is not None
            and (current_time - self._last_health_check) < self._health_check_interval
            and self._circuit_breaker.state == CircuitState.CLOSED
            and self._consecutive_successes >= 5  # Require stability before caching
        ):
            return True
        
        # SLOW PATH: Verify connection health with ping
        try:
            if self._redis is not None:
                await asyncio.wait_for(self._redis.ping(), timeout=2.0)
                # Connection is healthy, update cache and counters
                self._last_health_check = current_time
                self._consecutive_successes += 1
                if self._circuit_breaker.state != CircuitState.CLOSED:
                    self._circuit_breaker.reset()
                    logger.info("✅ Circuit breaker reset - Redis connection restored")
                return True
        except (asyncio.TimeoutError, ConnectionError, TimeoutError, Exception) as e:
            logger.warning(f"⚠️ Redis connection check failed: {type(e).__name__}: {e}. Attempting reconnect...")
            self._consecutive_successes = 0  # Reset on failure
            
        # Connection lost or never initialized, try to reconnect
        try:
            await self.initialize(force_reconnect=True)
            await asyncio.wait_for(self._redis.ping(), timeout=2.0)
            self._last_health_check = current_time
            self._consecutive_successes = 1  # Start counting again
            logger.info("✅ Redis reconnection successful")
            return True
        except Exception as e:
            logger.error(f"❌ Redis reconnection failed: {type(e).__name__}: {e}")
            self._consecutive_successes = 0
            return False
    
    @property
    def arq(self):
        """Get ARQ pool instance"""
        if self._arq_pool is None:
            raise RuntimeError("ARQ pool not initialized. Call initialize_arq() first.")
        return self._arq_pool
    
    @property
    def circuit_breaker(self) -> CircuitBreaker:
        """Get circuit breaker instance"""
        return self._circuit_breaker
    
    async def close(self):
        """Close Redis connections"""
        if self._redis:
            await self._redis.close()
            logger.info("Redis client closed")
        
        if self._arq_pool:
            await self._arq_pool.close()
            logger.info("ARQ pool closed")


def parse_redis_url(redis_url: str) -> dict:
    """Parse Redis URL into components for ARQ RedisSettings"""
    parsed = urlparse(redis_url)
    return {
        'host': parsed.hostname,
        'port': parsed.port or REDIS_PORT,
        'database': int(parsed.path.strip('/')) if parsed.path and parsed.path != '/' else REDIS_DB,
        'password': parsed.password
    }


# Global singleton instance
redis_client = RedisClient()


async def get_redis() -> redis.Redis:
    """Dependency injection for Redis client"""
    await redis_client.initialize()
    return redis_client.redis


async def get_arq_pool():
    """Dependency injection for ARQ pool"""
    await redis_client.initialize_arq()
    return redis_client.arq
