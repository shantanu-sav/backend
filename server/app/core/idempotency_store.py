"""
Idempotency Store for Redis-based request deduplication.

This module provides idempotent response caching to prevent duplicate execution
of state-changing operations across multiple backend instances. Essential for
handling network retries, user double-clicks, and multi-instance deployments.

Features:
- Request fingerprinting (operation + body hash)
- Response caching in Redis with configurable TTL
- In-progress request tracking (returns 409 Conflict)
- Graceful degradation when Redis unavailable
- Support for both success and error response caching

Architecture:
    Client → Middleware → IdempotencyStore.check_cache()
                ↓                    ↓
         Cache Miss           Cache Hit
                ↓                    ↓
    Execute Operation    Return Cached Response
                ↓
    IdempotencyStore.cache_response()

Usage:
    # Check if request already processed
    cached = await idempotency_store.get_cached_response(key)
    if cached:
        return cached['response']
    
    # Mark as in-progress
    await idempotency_store.mark_in_progress(key)
    
    # Execute operation
    result = await create_project(...)
    
    # Cache response
    await idempotency_store.cache_response(key, result, status_code=201)
"""

import asyncio
import hashlib
import json
import logging
from datetime import datetime
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class IdempotencyStore:
    """
    Redis-based idempotency store for response caching and deduplication.
    
    Stores request responses in Redis to prevent duplicate execution of
    state-changing operations. Supports in-progress tracking to handle
    concurrent requests with the same idempotency key.
    
    Key Format: "idempotency:{project_uid}:{operation}:{body_hash}"
    Value: JSON with status_code, response, state, timestamp
    
    States:
        - "in_progress": Operation currently executing (returns 409)
        - "completed": Operation finished (returns cached response)
    """
    
    def __init__(self, redis_client):
        """
        Initialize idempotency store.
        
        Args:
            redis_client: RedisClient instance from app.core.redis_client
        """
        self.redis_client = redis_client
        self._redis_available = True
        
        # TTL configuration
        self.success_ttl = 86400  # 24 hours for successful operations
        self.error_ttl = 3600      # 1 hour for failed operations (allow retry sooner)
        self.in_progress_ttl = 300 # 5 minutes for in-progress markers
    
    def generate_key(
        self,
        project_uid: str,
        operation: str,
        request_body: Dict[str, Any]
    ) -> str:
        """
        Generate idempotency key from request parameters.
        
        Format: "idempotency:{project_uid}:{operation}:{body_hash}"
        
        Args:
            project_uid: Project unique identifier
            operation: Operation name (e.g., "create", "update", "snapshot_create")
            request_body: Request body dict for hashing
        
        Returns:
            str: Idempotency key for Redis storage
        
        Example:
            key = generate_key("proj_123", "create", {"name": "Calculator"})
            # Returns: "idempotency:proj_123:create:a1b2c3d4"
        """
        # Sort dict keys for consistent hashing
        body_json = json.dumps(request_body, sort_keys=True)
        body_hash = hashlib.sha256(body_json.encode()).hexdigest()[:16]
        
        return f"idempotency:{project_uid}:{operation}:{body_hash}"
    
    async def get_cached_response(
        self,
        idempotency_key: str
    ) -> Optional[Dict[str, Any]]:
        """
        Retrieve cached response for idempotency key.
        
        Args:
            idempotency_key: Full idempotency key from generate_key()
        
        Returns:
            Dict with keys: status_code, response, state, created_at
            None if no cached response or Redis unavailable
        
        Response States:
            - "in_progress": Another request is currently processing
                            (caller should return 409 Conflict)
            - "completed": Request was processed, return cached response
        """
        try:
            # Only check connection if previously unavailable (avoids ping overhead)
            if not self._redis_available or not self.redis_client._redis:
                if not await self.redis_client.ensure_connection():
                    self._redis_available = False
                    return None
            
            cached_data = await self.redis_client._redis.get(idempotency_key)
            
            if cached_data:
                parsed = json.loads(cached_data)
                logger.info(
                    f"✅ Cache hit: {idempotency_key} (state: {parsed.get('state')})"
                )
                # Reset availability flag after successful operation
                self._redis_available = True
                return parsed
            
            # No cache hit, but Redis is working
            self._redis_available = True
            return None
            
        except (ConnectionError, TimeoutError) as e:
            # Connection-specific errors - mark failure and trigger immediate recheck
            logger.warning(f"Redis connection error during cache check: {e}")
            self._redis_available = False
            self.redis_client._consecutive_successes = 0  # Force immediate recheck
            # Attempt async reconnect for next request
            asyncio.create_task(self.redis_client.ensure_connection())
            return None
        except Exception as e:
            # Non-connection errors - don't mark unavailable
            logger.warning(f"Redis error for cache check: {e}")
            return None
    
    async def mark_in_progress(
        self,
        idempotency_key: str
    ) -> bool:
        """
        Mark request as currently in-progress.
        
        Prevents concurrent requests with same key from executing simultaneously.
        Uses short TTL (5 min) to auto-cleanup if process crashes.
        
        Args:
            idempotency_key: Full idempotency key
        
        Returns:
            bool: True if marked successfully, False if Redis unavailable
        """
        try:
            # Only check connection if previously unavailable (avoids ping overhead)
            if not self._redis_available or not self.redis_client._redis:
                if not await self.redis_client.ensure_connection():
                    self._redis_available = False
                    return False
            
            in_progress_data = {
                "state": "in_progress",
                "created_at": datetime.utcnow().isoformat(),
                "message": "Operation currently executing"
            }
            
            await self.redis_client._redis.setex(
                idempotency_key,
                self.in_progress_ttl,
                json.dumps(in_progress_data)
            )
            
            logger.debug(f"🔄 Marked in-progress: {idempotency_key}")
            # Reset availability flag after successful operation
            self._redis_available = True
            return True
            
        except (ConnectionError, TimeoutError) as e:
            logger.warning(f"Redis connection error marking in-progress: {e}")
            self._redis_available = False
            self.redis_client._consecutive_successes = 0  # Force immediate recheck
            asyncio.create_task(self.redis_client.ensure_connection())
            return False
        except Exception as e:
            logger.warning(f"Failed to mark in-progress: {e}")
            return False
    
    async def cache_response(
        self,
        idempotency_key: str,
        response_data: Any,
        status_code: int = 200
    ) -> bool:
        """
        Cache operation response for future idempotent requests.
        
        Stores full response with metadata for replay. Uses different TTLs
        for success vs error responses (errors expire sooner to allow retry).
        
        Args:
            idempotency_key: Full idempotency key
            response_data: Response body (dict, list, or primitive)
            status_code: HTTP status code (default 200)
        
        Returns:
            bool: True if cached successfully, False if Redis unavailable
        """
        try:
            # Only check connection if previously unavailable (avoids ping overhead)
            if not self._redis_available or not self.redis_client._redis:
                if not await self.redis_client.ensure_connection():
                    self._redis_available = False
                    return False
            
            redis = self.redis_client._redis
            
            # Determine TTL based on success/failure
            is_success = 200 <= status_code < 300
            ttl = self.success_ttl if is_success else self.error_ttl
            
            cached_data = {
                "status_code": status_code,
                "response": response_data,
                "state": "completed",
                "created_at": datetime.utcnow().isoformat(),
                "ttl": ttl
            }
            
            await redis.setex(
                idempotency_key,
                ttl,
                json.dumps(cached_data, default=str)  # Handle datetime serialization
            )
            
            logger.info(
                f"💾 Cached response: {idempotency_key} "
                f"(status={status_code}, ttl={ttl}s)"
            )
            # Reset availability flag after successful operation
            self._redis_available = True
            return True
            
        except (ConnectionError, TimeoutError) as e:
            logger.error(f"Redis connection error caching response: {e}")
            self._redis_available = False
            self.redis_client._consecutive_successes = 0  # Force immediate recheck
            asyncio.create_task(self.redis_client.ensure_connection())
            return False
        except Exception as e:
            logger.error(f"Failed to cache response: {e}")
            return False
    
    async def delete_cached_response(
        self,
        idempotency_key: str
    ) -> bool:
        """
        Delete cached response (useful for manual cleanup or testing).
        
        Args:
            idempotency_key: Full idempotency key
        
        Returns:
            bool: True if deleted, False if not found or Redis unavailable
        """
        try:
            # Only check connection if previously unavailable (avoids ping overhead)
            if not self._redis_available or not self.redis_client._redis:
                if not await self.redis_client.ensure_connection():
                    self._redis_available = False
                    return False
            
            deleted = await self.redis_client._redis.delete(idempotency_key)
            
            if deleted:
                logger.debug(f"🗑️ Deleted cached response: {idempotency_key}")
                # Reset availability flag after successful operation
                self._redis_available = True
                return True
            
            self._redis_available = True
            return False
            
        except Exception as e:
            logger.warning(f"Failed to delete cached response: {e}")
            self._redis_available = False
            return False
    
    async def get_stats(self) -> Dict[str, Any]:
        """
        Get idempotency store statistics (for monitoring).
        
        Returns:
            Dict with keys: total_keys, in_progress_count, completed_count
        """
        if not self._redis_available:
            return {
                "available": False,
                "message": "Redis unavailable"
            }
        
        try:
            if not self.redis_client._redis:
                await self.redis_client.initialize()
            redis = self.redis_client._redis
            
            # Count keys by pattern (may be slow on large datasets)
            all_keys = await redis.keys("idempotency:*")
            
            in_progress = 0
            completed = 0
            
            # Sample first 100 keys for state distribution
            for key in all_keys[:100]:
                data = await redis.get(key)
                if data:
                    parsed = json.loads(data)
                    if parsed.get("state") == "in_progress":
                        in_progress += 1
                    elif parsed.get("state") == "completed":
                        completed += 1
            
            return {
                "available": True,
                "total_keys": len(all_keys),
                "in_progress_count": in_progress,
                "completed_count": completed,
                "success_ttl": self.success_ttl,
                "error_ttl": self.error_ttl
            }
            
        except Exception as e:
            logger.error(f"Failed to get idempotency stats: {e}")
            return {
                "available": False,
                "error": str(e)
            }


# Singleton instance (initialized by middleware)
_idempotency_store: Optional[IdempotencyStore] = None


def get_idempotency_store(redis_client) -> IdempotencyStore:
    """
    Get or create singleton idempotency store instance.
    
    Args:
        redis_client: RedisClient instance
    
    Returns:
        IdempotencyStore singleton
    """
    global _idempotency_store
    
    if _idempotency_store is None:
        _idempotency_store = IdempotencyStore(redis_client)
    
    return _idempotency_store
