"""
Caching Strategies - Abstract Base Classes and Patterns

This module defines the Strategy pattern for Redis caching, providing
a flexible abstraction for different caching patterns:
- Cache-Aside (Lazy Loading)
- Write-Through (Synchronous Persistence)
- Write-Behind (Asynchronous Persistence)

The strategy pattern allows runtime selection of caching behavior
without modifying the core RedisMemoryService implementation.

Author: VibeBuilder Team
Version: 1.0.0
Date: December 2025
"""

from abc import ABC, abstractmethod
from enum import Enum
from typing import Optional, Any, Callable, Awaitable
import logging

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Ensure INFO level logs are output to console


class CachingPattern(Enum):
    """
    Enum defining available caching patterns.
    
    Patterns:
        CACHE_ASIDE: Lazy-loading pattern (read-heavy workloads)
            - Read: Check cache → Miss → Fetch DB → Store cache → Return
            - Write: Update DB → Invalidate cache
            - Use case: Context memory, conversation history
            
        WRITE_THROUGH: Synchronous persistence (critical data)
            - Read: Check cache → Miss → Fetch DB → Return
            - Write: Write to cache + DB synchronously
            - Use case: Session state, job status
            
        WRITE_BEHIND: Asynchronous persistence (high-throughput writes)
            - Read: Check cache → Miss → Fetch DB → Return
            - Write: Write to cache → Queue DB write (background)
            - Use case: Checkpoints, snapshots, analytics
    """
    CACHE_ASIDE = "cache_aside"
    WRITE_THROUGH = "write_through"
    WRITE_BEHIND = "write_behind"


class CachingStrategy(ABC):
    """
    Abstract base class defining the contract for all caching strategies.
    
    All strategies must implement read() and write() methods that handle
    cache and database interactions according to their specific pattern.
    
    Attributes:
        redis_service: Reference to RedisMemoryService for cache operations
        ttl: Time-to-live for cached entries (seconds)
    """
    
    def __init__(self, redis_service: Any, ttl: int = 3600):
        """
        Initialize the caching strategy.
        
        Args:
            redis_service: Instance of RedisMemoryService for cache operations
            ttl: Default TTL for cached entries in seconds (default: 3600 = 1 hour)
        """
        self.redis_service = redis_service
        self.ttl = ttl
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")
    
    @abstractmethod
    async def read(
        self,
        key: str,
        fetch_from_db: Callable[[], Awaitable[Optional[Any]]]
    ) -> Optional[Any]:
        """
        Read data using the specific caching pattern.
        
        Args:
            key: Redis cache key
            fetch_from_db: Async callable that fetches data from database on cache miss
                          Must return None if data not found in DB
        
        Returns:
            The cached or fetched data, or None if not found
            
        Raises:
            Exception: If critical errors occur during read operation
            
        Example:
            >>> async def fetch_context():
            ...     return await db.get_context(project_uid, user_uid)
            >>> data = await strategy.read("context:project:user", fetch_context)
        """
        pass
    
    @abstractmethod
    async def write(
        self,
        key: str,
        value: Any,
        persist_to_db: Callable[[Any], Awaitable[bool]]
    ) -> bool:
        """
        Write data using the specific caching pattern.
        
        Args:
            key: Redis cache key
            value: Data to write (will be JSON serialized)
            persist_to_db: Async callable that persists data to database
                          Must return True on success, False on failure
        
        Returns:
            True if write succeeded (cache and/or DB), False otherwise
            
        Raises:
            Exception: If critical errors occur during write operation
            
        Example:
            >>> async def save_context(data):
            ...     return await db.save_context(project_uid, user_uid, data)
            >>> success = await strategy.write("context:project:user", context_data, save_context)
        """
        pass
    
    def _log_operation(self, operation: str, key: str, status: str, elapsed_ms: float = None):
        """
        Helper method to log cache operations with consistent formatting.
        
        Args:
            operation: Operation name (read, write, invalidate, etc.)
            key: Cache key involved
            status: Operation status (hit, miss, success, failure)
            elapsed_ms: Optional elapsed time in milliseconds
        """
        msg = f"[{self.__class__.__name__}] {operation.upper()} {status.upper()} for key: {key}"
        if elapsed_ms is not None:
            msg += f" ({elapsed_ms:.2f}ms)"
        self.logger.info(msg)
    
    async def save(
        self,
        project_uid: str,
        project_id: int,
        phase: str,
        user_message: str,
        ai_response: str,
        user_id: int = None,
        workspace_id: int = None,
        replace: bool = False
    ) -> bool:
        """High-level save wrapper for strategy pattern integration."""
        print(f"🚀🚀🚀 STRATEGY save() called: {project_uid}:{phase}, replace={replace}")
        self.logger.info(f"🔵 Strategy.save() called: project={project_uid}, phase={phase}, replace={replace}")
        """
        High-level save method for redis_memory_service integration.
        
        This method provides a convenience wrapper that constructs the cache key
        and persistence callback, then delegates to the strategy's write() method.
        
        Args:
            project_uid: Project unique identifier
            project_id: Project database ID
            phase: Memory phase
            user_message: User message to save
            ai_response: AI response to save
            user_id: User database ID
            workspace_id: Workspace database ID
            replace: If True, replace entire phase; if False, append
            
        Returns:
            bool: True if save succeeded
        """
        # Construct cache key
        key = self.redis_service._get_phase_key(project_uid, phase)
        
        # Format content
        if replace:
            value = f"User: {user_message}\nAssistant: {ai_response}"
        else:
            value = f"\nUser: {user_message}\nAssistant: {ai_response}"
        
        # Create persistence callback
        async def persist_to_db(content):
            try:
                # Import here to avoid circular dependency
                from app.services.v1.context_history_service import context_history_service
                
                # Use context_history_service to persist
                await context_history_service.save_context_phase(
                    project_uid=project_uid,
                    project_id=project_id,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    phase=phase,
                    phase_data={
                        "user_message": user_message,
                        "ai_response": ai_response
                    }
                )
                return True
            except Exception as e:
                self.logger.error(f"DB persistence failed: {e}")
                return False
        
        # Delegate to strategy's write method
        self.logger.info(f"🔵 CacheAsideStrategy.save() delegating to write() for {project_uid}:{phase}")
        result = await self.write(key, value, persist_to_db)
        self.logger.info(f"✅ CacheAsideStrategy.save() completed for {project_uid}:{phase}, result={result}")
        return result
    
    async def get(self, project_uid: str, phase: str) -> str:
        """
        High-level get method for redis_memory_service integration.
        
        This method provides a convenience wrapper that constructs the cache key
        and fetch callback, then delegates to the strategy's read() method.
        
        Args:
            project_uid: Project unique identifier
            phase: Memory phase
            
        Returns:
            str: Phase memory content or empty string
        """
        # Construct cache key
        key = self.redis_service._get_phase_key(project_uid, phase)
        
        # Create fetch callback
        async def fetch_from_db():
            try:
                # Import here to avoid circular dependency
                from app.services.v1.context_history_service import context_history_service
                
                # Fetch from database
                content = await self.redis_service._fallback_get_phase_from_db(project_uid, phase)
                return content
            except Exception as e:
                self.logger.error(f"DB fetch failed: {e}")
                return ""
        
        # Delegate to strategy's read method
        result = await self.read(key, fetch_from_db)
        return result if result else ""


class CacheAsideStrategy(CachingStrategy):
    """
    Cache-Aside (Lazy Loading) Strategy Implementation.
    
    This is the most common caching pattern, optimized for read-heavy workloads
    where the application code is responsible for keeping the cache in sync with
    the database.
    
    Read Flow:
        1. Check cache for data
        2. If HIT: Return cached data immediately (< 5ms)
        3. If MISS: Fetch from database → Store in cache → Return data
    
    Write Flow:
        1. Write data to database first (source of truth)
        2. Invalidate (delete) cache entry
        3. Next read will lazy-load fresh data from DB
    
    Benefits:
        - Simple and reliable
        - Cache only contains requested data (no waste)
        - DB is always authoritative (no consistency issues)
        - Failed cache operations don't block DB operations
    
    Use Cases:
        - Context memory (conversation history)
        - User preferences
        - Configuration data
        - Any read-heavy, eventually-consistent data
    """
    
    async def read(
        self,
        key: str,
        fetch_from_db: Callable[[], Awaitable[Optional[Any]]]
    ) -> Optional[Any]:
        """
        Read data with Cache-Aside pattern.
        
        Implementation follows redis_memory_service.get_phase_memory() pattern:
        - Try Redis first with O(1) lookup
        - Extend TTL on cache hit (keep active data longer)
        - On miss, fetch from DB and cache the result
        - Return None if not found anywhere
        
        Args:
            key: Redis cache key
            fetch_from_db: Async function to fetch from database on cache miss
        
        Returns:
            Cached or fetched data, or None if not found
        """
        import time
        start_time = time.time()
        
        try:
            # Step 1: Try to get from cache
            client = await self.redis_service.connection_manager.get_client()
            cached_result = await client.get(key)
            
            if cached_result:
                # Cache HIT - decode and return
                try:
                    # Handle both bytes and string responses
                    if isinstance(cached_result, bytes):
                        data = cached_result.decode('utf-8')
                    else:
                        data = cached_result
                    
                    # Extend TTL on access (keep active conversations longer)
                    await client.expire(key, self.ttl)
                    
                    elapsed_ms = (time.time() - start_time) * 1000
                    self._log_operation("read", key, "cache_hit", elapsed_ms)
                    
                    return data
                    
                except Exception as decode_error:
                    self.logger.warning(f"Cache decode failed for {key}: {decode_error}, fetching from DB")
                    # Fall through to DB fetch
            
            # Step 2: Cache MISS - fetch from database
            self._log_operation("read", key, "cache_miss")
            
            db_start = time.time()
            data = await fetch_from_db()
            db_elapsed_ms = (time.time() - db_start) * 1000
            
            if data is None:
                self.logger.info(f"[CacheAsideStrategy] Data not found in DB for key: {key}")
                return None
            
            # Step 3: Store fetched data in cache for future reads
            try:
                # Encode data if it's a string
                cache_value = data.encode('utf-8') if isinstance(data, str) else data
                await client.set(key, cache_value, ex=self.ttl)
                
                self.logger.info(
                    f"[CacheAsideStrategy] Cached DB result for {key} "
                    f"(DB fetch: {db_elapsed_ms:.2f}ms)"
                )
            except Exception as cache_error:
                # Cache write failure is non-critical - we still have the data
                self.logger.warning(f"Failed to cache data for {key}: {cache_error}")
            
            elapsed_ms = (time.time() - start_time) * 1000
            self._log_operation("read", key, "db_fallback_complete", elapsed_ms)
            
            return data
            
        except Exception as e:
            self.logger.error(f"[CacheAsideStrategy] Read failed for {key}: {e}")
            
            # Final fallback: try DB directly (bypass cache entirely)
            try:
                return await fetch_from_db()
            except Exception as db_error:
                self.logger.error(f"[CacheAsideStrategy] DB fallback also failed: {db_error}")
                return None
    
    async def write(
        self,
        key: str,
        value: Any,
        persist_to_db: Callable[[Any], Awaitable[bool]]
    ) -> bool:
        """
        Write data with Cache-Aside pattern.
        
        Implementation follows redis_memory_service write pattern:
        - Write to database FIRST (DB is source of truth)
        - Invalidate (delete) cache entry on successful DB write
        - Next read will fetch fresh data from DB and cache it
        
        This approach ensures:
        - No stale data in cache
        - DB is always consistent
        - Cache failures don't affect data integrity
        
        Args:
            key: Redis cache key
            value: Data to write (will be persisted to DB)
            persist_to_db: Async function to persist data to database
        
        Returns:
            True if DB write succeeded, False otherwise
        """
        import time
        start_time = time.time()
        
        try:
            # Step 1: Write to database FIRST (source of truth)
            self.logger.info(f"[CacheAsideStrategy] Writing to DB for key: {key}")
            
            db_success = await persist_to_db(value)
            
            if not db_success:
                self.logger.error(f"[CacheAsideStrategy] DB write failed for {key}")
                return False
            
            db_elapsed_ms = (time.time() - start_time) * 1000
            self.logger.info(
                f"[CacheAsideStrategy] DB write succeeded for {key} ({db_elapsed_ms:.2f}ms)"
            )
            
            # Step 2: Update cache with new value (instead of invalidating)
            # This ensures Redis has the latest data immediately
            try:
                client = await self.redis_service.connection_manager.get_client()
                
                # Encode value if it's a string
                cache_value = value.encode('utf-8') if isinstance(value, str) else value
                await client.set(key, cache_value, ex=self.ttl)
                
                self._log_operation("write", key, "cache_updated")
                self.logger.info(f"[CacheAsideStrategy] Cache updated for {key}")
                    
            except Exception as cache_error:
                # Cache write failure is non-critical
                # DB write succeeded, so data is safe
                self.logger.warning(
                    f"Failed to update cache for {key}: {cache_error} "
                    "(DB write succeeded, cache will be loaded on next read)"
                )
            
            elapsed_ms = (time.time() - start_time) * 1000
            self._log_operation("write", key, "complete", elapsed_ms)
            
            return True
            
        except Exception as e:
            self.logger.error(f"[CacheAsideStrategy] Write failed for {key}: {e}")
            return False


class WriteThroughStrategy(CachingStrategy):
    """
    Write-Through Strategy - Placeholder for Future Implementation.
    
    In Write-Through caching:
        Read: Check cache → If miss → Fetch DB → Return
        Write: Write to cache AND database synchronously → Return after both complete
    
    Benefits:
        - Cache is always up-to-date
        - No stale data
        - Immediate consistency
    
    Drawbacks:
        - Write latency is sum of cache + DB writes
        - More complex error handling
    
    Use Cases (Future):
        - Session state management
        - Job status tracking
        - Critical data requiring immediate consistency
    
    Status: Placeholder - will be implemented when session management is added
    """
    
    async def read(
        self,
        key: str,
        fetch_from_db: Callable[[], Awaitable[Optional[Any]]]
    ) -> Optional[Any]:
        """Read with Write-Through pattern (placeholder)."""
        raise NotImplementedError(
            "WriteThroughStrategy.read() is not yet implemented. "
            "This pattern will be added in Phase 2 for session management. "
            "Use CacheAsideStrategy for now."
        )
    
    async def write(
        self,
        key: str,
        value: Any,
        persist_to_db: Callable[[Any], Awaitable[bool]]
    ) -> bool:
        """Write with Write-Through pattern (placeholder)."""
        raise NotImplementedError(
            "WriteThroughStrategy.write() is not yet implemented. "
            "This pattern will be added in Phase 2 for session management. "
            "Use CacheAsideStrategy for now."
        )


class WriteBehindStrategy(CachingStrategy):
    """
    Write-Behind (Write-Back) Strategy - Asynchronous Persistence.
    
    In Write-Behind caching:
        Read: Check cache → If miss → Fetch DB → Store in cache → Return
        Write: Write to cache immediately → Queue DB write (async) → Return fast
    
    Benefits:
        - Lowest write latency (< 10ms perceived)
        - High throughput for write-heavy workloads
        - Non-blocking for API responses
        - Batching opportunities for efficiency
    
    Drawbacks:
        - Risk of data loss if cache fails before DB sync
        - Eventual consistency (DB lags cache)
        - More complex error handling
    
    Use Cases:
        - Conversation saves (chat applications)
        - Analytics/metrics collection
        - Bulk import operations
        - Non-critical audit logs
    
    Implementation:
        - Uses asyncio.Queue for background processing
        - Single worker task processes queued writes
        - Queue size: 1000 items (prevents memory overflow)
        - Fallback to immediate write if queue full
    """
    
    def __init__(self, redis_service: Any, ttl: int = 3600):
        """Initialize Write-Behind strategy with queue management."""
        super().__init__(redis_service, ttl)
        
        # Import asyncio here to avoid issues
        import asyncio
        
        # Write queue for background persistence
        self._write_queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        
        # Background worker task
        self._worker_task: Optional[asyncio.Task] = None
        
        # Statistics
        self._queued_writes = 0
        self._failed_writes = 0
        self._immediate_writes = 0  # Fallback count
    
    async def _start_worker(self):
        """Start background worker task for processing queued writes."""
        import asyncio
        
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._background_worker())
            self.logger.info("Write-Behind background worker started")
    
    async def _background_worker(self):
        """Background worker to process queued DB writes."""
        import asyncio
        
        self.logger.info("Write-Behind worker loop started")
        
        while True:
            try:
                # Get next write task (blocks if empty)
                write_task = await self._write_queue.get()
                
                # Extract task data
                key = write_task['key']
                value = write_task['value']
                persist_fn = write_task['persist_fn']
                queued_at = write_task['timestamp']
                
                # Calculate queue delay
                import time
                queue_delay_ms = (time.time() - queued_at) * 1000
                
                # Execute DB persist
                try:
                    success = await persist_fn(value)
                    if success:
                        self.logger.debug(
                            f"[WriteBehindStrategy] Background DB write succeeded for {key} "
                            f"(queue delay: {queue_delay_ms:.2f}ms)"
                        )
                    else:
                        self._failed_writes += 1
                        self.logger.error(f"[WriteBehindStrategy] Background DB write failed for {key}")
                        
                except Exception as e:
                    self._failed_writes += 1
                    self.logger.error(f"[WriteBehindStrategy] Background DB write exception for {key}: {e}")
                
                # Mark task done
                self._write_queue.task_done()
                
                # Optional: Small delay for batching (reduces DB load)
                await asyncio.sleep(0.01)  # 10ms batching window
                
            except asyncio.CancelledError:
                self.logger.info("Write-Behind worker cancelled, draining queue...")
                # Drain remaining queue items before shutdown
                while not self._write_queue.empty():
                    try:
                        write_task = self._write_queue.get_nowait()
                        await write_task['persist_fn'](write_task['value'])
                        self._write_queue.task_done()
                        self.logger.info(f"Drained write for {write_task['key']}")
                    except Exception as e:
                        self.logger.error(f"Error draining queue: {e}")
                break
                
            except Exception as e:
                self.logger.error(f"[WriteBehindStrategy] Worker error: {e}")
                await asyncio.sleep(1)  # Backoff on error
    
    async def read(
        self,
        key: str,
        fetch_from_db: Callable[[], Awaitable[Optional[Any]]]
    ) -> Optional[Any]:
        """
        Read with Write-Behind pattern (same as Cache-Aside).
        
        Since Write-Behind focuses on write optimization, reads follow
        the standard Cache-Aside pattern: check cache first, fallback to DB.
        
        Args:
            key: Redis cache key
            fetch_from_db: Async function to fetch from database on cache miss
        
        Returns:
            Cached or fetched data, or None if not found
        """
        import time
        start_time = time.time()
        
        try:
            # Step 1: Try cache first
            client = await self.redis_service.connection_manager.get_client()
            cached_result = await client.get(key)
            
            if cached_result:
                # Cache HIT
                try:
                    if isinstance(cached_result, bytes):
                        data = cached_result.decode('utf-8')
                    else:
                        data = cached_result
                    
                    await client.expire(key, self.ttl)
                    
                    elapsed_ms = (time.time() - start_time) * 1000
                    self._log_operation("read", key, "cache_hit", elapsed_ms)
                    
                    return data
                    
                except Exception as decode_error:
                    self.logger.warning(f"Cache decode failed for {key}: {decode_error}")
            
            # Step 2: Cache MISS - fetch from DB
            self._log_operation("read", key, "cache_miss")
            
            data = await fetch_from_db()
            
            if data is None:
                return None
            
            # Step 3: Cache the result
            try:
                cache_value = data.encode('utf-8') if isinstance(data, str) else data
                await client.set(key, cache_value, ex=self.ttl)
            except Exception as cache_error:
                self.logger.warning(f"Failed to cache data for {key}: {cache_error}")
            
            elapsed_ms = (time.time() - start_time) * 1000
            self._log_operation("read", key, "db_fallback_complete", elapsed_ms)
            
            return data
            
        except Exception as e:
            self.logger.error(f"[WriteBehindStrategy] Read failed for {key}: {e}")
            try:
                return await fetch_from_db()
            except Exception as db_error:
                self.logger.error(f"[WriteBehindStrategy] DB fallback failed: {db_error}")
                return None
    
    async def write(
        self,
        key: str,
        value: Any,
        persist_to_db: Callable[[Any], Awaitable[bool]]
    ) -> bool:
        """
        Write with Write-Behind pattern - immediate cache, queued DB.
        
        This method provides the fastest write performance by:
        1. Writing to cache immediately (< 5ms)
        2. Queuing the DB write for background processing
        3. Returning to caller without blocking on DB
        
        Args:
            key: Redis cache key
            value: Data to write
            persist_to_db: Async function to persist data to database
        
        Returns:
            True if cache write succeeded (DB write is queued)
        """
        import time
        import asyncio
        
        start_time = time.time()
        
        try:
            # Step 1: Write to cache IMMEDIATELY (non-blocking)
            client = await self.redis_service.connection_manager.get_client()
            cache_value = value.encode('utf-8') if isinstance(value, str) else value
            await client.set(key, cache_value, ex=self.ttl)
            
            cache_elapsed_ms = (time.time() - start_time) * 1000
            self.logger.info(
                f"[WriteBehindStrategy] Cache write succeeded for {key} ({cache_elapsed_ms:.2f}ms)"
            )
            
            # Step 2: Queue DB write for background processing
            try:
                # Ensure worker is running
                if self._worker_task is None or self._worker_task.done():
                    await self._start_worker()
                
                # Try to queue (non-blocking)
                write_task = {
                    'key': key,
                    'value': value,
                    'persist_fn': persist_to_db,
                    'timestamp': time.time()
                }
                
                self._write_queue.put_nowait(write_task)
                self._queued_writes += 1
                
                self.logger.debug(
                    f"[WriteBehindStrategy] DB write queued for {key} "
                    f"(queue size: {self._write_queue.qsize()})"
                )
                
            except asyncio.QueueFull:
                # Queue full - fallback to immediate DB write
                self._immediate_writes += 1
                self.logger.warning(
                    f"[WriteBehindStrategy] Queue full, immediate DB write for {key}"
                )
                
                # Execute DB write immediately (blocking)
                try:
                    await persist_to_db(value)
                except Exception as db_error:
                    self.logger.error(f"Immediate DB write failed for {key}: {db_error}")
                    # Cache write succeeded, so return True anyway
            
            # Step 3: Return immediately (non-blocking)
            elapsed_ms = (time.time() - start_time) * 1000
            self._log_operation("write", key, "complete_nonblocking", elapsed_ms)
            
            return True
            
        except Exception as e:
            self.logger.error(f"[WriteBehindStrategy] Write failed for {key}: {e}")
            
            # Fallback: try direct DB write
            try:
                await persist_to_db(value)
                return True
            except Exception as db_error:
                self.logger.error(f"[WriteBehindStrategy] Fallback DB write failed: {db_error}")
                return False
    
    async def shutdown(self):
        """Gracefully shutdown Write-Behind strategy, draining queue."""
        if self._worker_task:
            self.logger.info("Shutting down Write-Behind worker...")
            
            # Cancel worker (triggers queue drain)
            self._worker_task.cancel()
            
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            
            self.logger.info(
                f"Write-Behind shutdown complete. "
                f"Stats: Queued={self._queued_writes}, Failed={self._failed_writes}, "
                f"Immediate={self._immediate_writes}"
            )
    
    def get_stats(self) -> dict:
        """Get queue statistics for monitoring."""
        return {
            'queue_size': self._write_queue.qsize(),
            'queue_max': self._write_queue.maxsize,
            'queued_writes_total': self._queued_writes,
            'failed_writes_total': self._failed_writes,
            'immediate_writes_total': self._immediate_writes,
            'queue_utilization_pct': (self._write_queue.qsize() / self._write_queue.maxsize * 100),
            'worker_running': self._worker_task is not None and not self._worker_task.done()
        }
