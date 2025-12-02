"""
Distributed Lock using Redis for multi-instance coordination.

This module provides Redis-based distributed locking to prevent concurrent execution
of the same operation across multiple backend instances. Critical for idempotency
in horizontally-scaled deployments.

Features:
- Context manager for automatic lock acquisition/release
- Configurable timeout and TTL
- Automatic cleanup on crash (TTL-based)
- Graceful degradation when Redis unavailable
- Lock extension for long-running operations

Usage:
    async with DistributedLock(redis_client, "project:123:create", timeout=30):
        # Only one instance executes this block at a time
        await create_project(...)
"""

import asyncio
import logging
import time
import uuid
from typing import Optional
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)


class DistributedLock:
    """
    Redis-based distributed lock with context manager support.
    
    Prevents concurrent execution of operations across multiple backend instances.
    Uses Redis SET NX EX for atomic lock acquisition with TTL.
    
    Example:
        # Acquire lock for project creation
        async with DistributedLock(redis, "project:abc123:create", timeout=30):
            project = await create_project(...)
        
        # Lock automatically released after context exit
        # If process crashes, Redis TTL automatically releases after 30s
    """
    
    def __init__(
        self,
        redis_client,
        lock_key: str,
        timeout: float = 30.0,
        ttl: int = 60,
        retry_delay: float = 0.1
    ):
        """
        Initialize distributed lock.
        
        Args:
            redis_client: RedisClient instance from app.core.redis_client
            lock_key: Unique identifier for the lock (e.g., "project:123:create")
            timeout: Max seconds to wait for lock acquisition (default 30s)
            ttl: Lock expiration time in seconds (default 60s, prevents deadlock on crash)
            retry_delay: Seconds between lock acquisition attempts (default 0.1s)
        """
        self.redis_client = redis_client
        self.lock_key = f"lock:{lock_key}"  # Namespace locks to avoid collisions
        self.timeout = timeout
        self.ttl = ttl
        self.retry_delay = retry_delay
        self.lock_value = str(uuid.uuid4())  # Unique token to prevent wrong unlock
        self.acquired = False
        self._redis_available = True
    
    async def acquire(self) -> bool:
        """
        Acquire the distributed lock with timeout.
        
        Attempts to acquire lock by setting Redis key with NX (only if not exists)
        and EX (expiration time). Retries until timeout is reached.
        
        Returns:
            bool: True if lock acquired, False if timeout or Redis unavailable
        """
        start_time = time.time()
        
        while time.time() - start_time < self.timeout:
            try:
                redis = await self.redis_client.get_client()
                
                # SET key value NX EX ttl - atomic operation
                # Returns True only if key didn't exist (lock acquired)
                acquired = await redis.set(
                    self.lock_key,
                    self.lock_value,
                    nx=True,  # Only set if not exists
                    ex=self.ttl  # Expire after TTL seconds
                )
                
                if acquired:
                    self.acquired = True
                    logger.info(f"🔒 Lock acquired: {self.lock_key}")
                    return True
                
                # Lock held by another instance, wait and retry
                await asyncio.sleep(self.retry_delay)
                
            except Exception as e:
                logger.warning(f"Redis unavailable for lock {self.lock_key}: {e}")
                self._redis_available = False
                # Graceful degradation: proceed without lock (logged as warning)
                return False
        
        # Timeout reached
        logger.warning(
            f"⏱️ Lock acquisition timeout after {self.timeout}s: {self.lock_key}"
        )
        return False
    
    async def release(self):
        """
        Release the distributed lock safely.
        
        Uses Lua script to atomically check lock value and delete only if we own it.
        Prevents releasing locks acquired by other instances.
        """
        if not self.acquired or not self._redis_available:
            return
        
        try:
            redis = await self.redis_client.get_client()
            
            # Lua script for atomic check-and-delete
            # Only delete if the lock value matches our token
            lua_script = """
            if redis.call("GET", KEYS[1]) == ARGV[1] then
                return redis.call("DEL", KEYS[1])
            else
                return 0
            end
            """
            
            released = await redis.eval(lua_script, 1, self.lock_key, self.lock_value)
            
            if released:
                logger.info(f"🔓 Lock released: {self.lock_key}")
            else:
                logger.warning(
                    f"Lock expired or owned by another instance: {self.lock_key}"
                )
            
            self.acquired = False
            
        except Exception as e:
            logger.error(f"Error releasing lock {self.lock_key}: {e}")
    
    async def extend(self, additional_ttl: int = 60):
        """
        Extend lock TTL for long-running operations.
        
        Useful when operation takes longer than expected but still needs to hold lock.
        
        Args:
            additional_ttl: Additional seconds to extend lock (default 60s)
        
        Returns:
            bool: True if extended, False if lock lost or Redis unavailable
        """
        if not self.acquired or not self._redis_available:
            return False
        
        try:
            redis = await self.redis_client.get_client()
            
            # Only extend if we still own the lock
            lua_script = """
            if redis.call("GET", KEYS[1]) == ARGV[1] then
                return redis.call("EXPIRE", KEYS[1], ARGV[2])
            else
                return 0
            end
            """
            
            extended = await redis.eval(
                lua_script, 1, self.lock_key, self.lock_value, additional_ttl
            )
            
            if extended:
                logger.debug(f"Lock extended by {additional_ttl}s: {self.lock_key}")
                return True
            else:
                logger.warning(f"Lock lost, cannot extend: {self.lock_key}")
                self.acquired = False
                return False
                
        except Exception as e:
            logger.error(f"Error extending lock {self.lock_key}: {e}")
            return False
    
    async def __aenter__(self):
        """Context manager entry - acquire lock"""
        acquired = await self.acquire()
        if not acquired and self._redis_available:
            # Only raise if Redis is available but lock not acquired (timeout)
            raise TimeoutError(
                f"Could not acquire lock {self.lock_key} within {self.timeout}s. "
                "Another operation may be in progress."
            )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - release lock"""
        await self.release()
        return False  # Don't suppress exceptions


@asynccontextmanager
async def acquire_lock(
    redis_client,
    lock_key: str,
    timeout: float = 30.0,
    ttl: int = 60
):
    """
    Convenience async context manager for distributed locks.
    
    Simplified usage pattern for common cases.
    
    Example:
        async with acquire_lock(redis, "project:123:update", timeout=20):
            await update_project(...)
    
    Args:
        redis_client: RedisClient instance
        lock_key: Unique lock identifier
        timeout: Max seconds to wait for acquisition
        ttl: Lock expiration time in seconds
    
    Yields:
        DistributedLock instance
    
    Raises:
        TimeoutError: If lock cannot be acquired within timeout
    """
    lock = DistributedLock(redis_client, lock_key, timeout=timeout, ttl=ttl)
    
    try:
        acquired = await lock.acquire()
        if not acquired and lock._redis_available:
            raise TimeoutError(
                f"Could not acquire lock {lock_key} within {timeout}s"
            )
        yield lock
    finally:
        await lock.release()
