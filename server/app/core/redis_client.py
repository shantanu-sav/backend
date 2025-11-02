"""
Redis client configuration for session management, streaming, and ARQ integration.

This module provides:
- Async Redis client for Stream and Pub/Sub operations
- Connection pooling for performance
- ARQ integration for background jobs
"""

import os
import logging
from typing import Optional
import redis.asyncio as redis
from arq import create_pool
from arq.connections import RedisSettings

logger = logging.getLogger(__name__)


class RedisClient:
    """Singleton Redis client for async operations"""
    
    _instance: Optional['RedisClient'] = None
    _redis: Optional[redis.Redis] = None
    _arq_pool: Optional = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
    
    async def initialize(self):
        """Initialize Redis connection pool"""
        if self._redis is not None:
            return  # Already initialized
        
        redis_host = os.getenv("REDIS_HOST", "redis")
        redis_port = int(os.getenv("REDIS_PORT", 6379))
        redis_db = int(os.getenv("REDIS_DB", 0))
        redis_password = os.getenv("REDIS_PASSWORD", None)
        
        logger.info(f"🔧 Redis Client Config: host={redis_host}, port={redis_port}, db={redis_db}")
        
        # Create async Redis client with connection pool
        self._redis = await redis.from_url(
            f"redis://{redis_host}:{redis_port}/{redis_db}",
            password=redis_password,
            encoding="utf-8",
            decode_responses=True,
            max_connections=50,  # Connection pool size
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        
        logger.info(f"✅ Redis client initialized: {redis_host}:{redis_port}")
    
    async def initialize_arq(self):
        """Initialize ARQ connection pool for job enqueuing"""
        if self._arq_pool is not None:
            return  # Already initialized
        
        redis_host = os.getenv("REDIS_HOST", "redis")
        redis_port = int(os.getenv("REDIS_PORT", 6379))
        redis_db = int(os.getenv("REDIS_DB", 0))
        redis_password = os.getenv("REDIS_PASSWORD", None)
        
        # Create ARQ Redis pool
        self._arq_pool = await create_pool(
            RedisSettings(
                host=redis_host,
                port=redis_port,
                database=redis_db,
                password=redis_password,
            )
        )
        
        logger.info(f"✅ ARQ pool initialized: {redis_host}:{redis_port}")
    
    @property
    def redis(self) -> redis.Redis:
        """Get Redis client instance"""
        if self._redis is None:
            raise RuntimeError("Redis client not initialized. Call initialize() first.")
        return self._redis
    
    @property
    def arq(self):
        """Get ARQ pool instance"""
        if self._arq_pool is None:
            raise RuntimeError("ARQ pool not initialized. Call initialize_arq() first.")
        return self._arq_pool
    
    async def close(self):
        """Close Redis connections"""
        if self._redis:
            await self._redis.close()
            logger.info("Redis client closed")
        
        if self._arq_pool:
            await self._arq_pool.close()
            logger.info("ARQ pool closed")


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
