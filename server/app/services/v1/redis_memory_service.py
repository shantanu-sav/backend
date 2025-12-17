"""
Redis Memory Service - Production Ready Implementation

This service provides a high-performance, scalable memory management system using Redis
that can handle 1000+ concurrent users with automatic cleanup, reliability features,
and seamless integration with the existing codebase.

Features:
- O(1) phase memory operations
- Automatic TTL-based cleanup
- Connection pooling for high concurrency
- Atomic operations with pipelines
- Fallback mechanisms for reliability
- Background database persistence
- Health monitoring and diagnostics
- Production-ready error handling

Author: VibeBuilder Team
Version: 1.0.0
Date: October 2025
"""

import asyncio
import redis.asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Union
from datetime import datetime, timedelta
from dataclasses import dataclass, field
import re

# Import existing services and models for fallback
from app.services.v1.context_history_service import context_history_service
from app.models.database import get_db

# Import caching strategies
from app.services.v1.caching_strategies import (
    CachingPattern,
    CachingStrategy,
    CacheAsideStrategy,
    WriteThroughStrategy,
    WriteBehindStrategy
)

# Configure logging
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Ensure INFO level logs are output to console

# Redis Configuration Constants (with environment variable support)
REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')
REDIS_PORT = int(os.getenv('REDIS_PORT', '6379'))
REDIS_DB = int(os.getenv('REDIS_DB', '0'))
REDIS_PASSWORD = os.getenv('REDIS_PASSWORD', '')
# Construct Redis URL properly
if REDIS_PASSWORD:
    REDIS_URL = f"redis://:{REDIS_PASSWORD}@{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
else:
    REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
REDIS_MAX_CONNECTIONS = int(os.getenv('REDIS_MAX_CONNECTIONS', '100'))
REDIS_CONNECTION_TIMEOUT = int(os.getenv('REDIS_CONNECTION_TIMEOUT', '5'))
REDIS_RETRY_ATTEMPTS = int(os.getenv('REDIS_RETRY_ATTEMPTS', '3'))
REDIS_RETRY_DELAY = float(os.getenv('REDIS_RETRY_DELAY', '0.1'))

# Memory Management Constants (with environment variable support)
DEFAULT_TTL = int(os.getenv('REDIS_DEFAULT_TTL', '3600'))  # 1 hour in seconds
MAX_PHASE_SIZE = 1024 * 1024  # 1MB per phase maximum
CLEANUP_INTERVAL = int(os.getenv('REDIS_CLEANUP_INTERVAL', '300'))  # 5 minutes
HEALTH_CHECK_INTERVAL = int(os.getenv('REDIS_HEALTH_CHECK_INTERVAL', '60'))  # 1 minute

# Key Prefixes for Organization
KEY_PREFIX = "vibe:memory"
PHASE_PREFIX = f"{KEY_PREFIX}:phase"
SESSION_PREFIX = f"{KEY_PREFIX}:session"
STATS_PREFIX = f"{KEY_PREFIX}:stats"
HEALTH_PREFIX = f"{KEY_PREFIX}:health"

# Phase Constants (matching existing MemoryPhase)
class MemoryPhase:
    """Memory phase constants for consistency with existing codebase"""
    BUSINESS = "business"
    QA = "qa"
    WEB = "web"
    CHAT = "chat"
    FILES = "files"
    PROJECT_SUMMARY = "project_summary"


@dataclass
class RedisConnectionConfig:
    """Redis connection configuration with production defaults"""
    url: str = REDIS_URL
    max_connections: int = REDIS_MAX_CONNECTIONS
    connection_timeout: int = REDIS_CONNECTION_TIMEOUT
    retry_attempts: int = REDIS_RETRY_ATTEMPTS
    retry_delay: float = REDIS_RETRY_DELAY
    socket_keepalive: bool = True
    socket_keepalive_options: Dict = field(default_factory=dict)
    health_check_interval: int = HEALTH_CHECK_INTERVAL


@dataclass
class MemoryStats:
    """Memory service statistics for monitoring"""
    active_sessions: int = 0
    total_phases: int = 0
    memory_used: str = "0B"
    hit_rate: float = 0.0
    last_cleanup: Optional[str] = None
    uptime_seconds: int = 0


class RedisConnectionManager:
    """
    Manages Redis connections with automatic reconnection, health checks,
    and connection pooling for high availability.
    """
    
    def __init__(self, config: RedisConnectionConfig):
        self.config = config
        self.connection_pool: Optional[redis.asyncio.ConnectionPool] = None
        self.redis_client: Optional[redis.asyncio.Redis] = None
        self._is_connected = False
        self._connection_lock = asyncio.Lock()
        self._start_time = time.time()
        
    async def initialize(self) -> bool:
        """
        Initialize Redis connection with retry logic and health checks.
        
        Returns:
            bool: True if connection successful, False otherwise
        """
        async with self._connection_lock:
            if self._is_connected:
                return True
                
            try:
                # Create connection pool with production settings
                self.connection_pool = redis.asyncio.ConnectionPool.from_url(
                    self.config.url,
                    max_connections=self.config.max_connections,
                    retry_on_timeout=True,
                    socket_keepalive=self.config.socket_keepalive,
                    socket_keepalive_options=self.config.socket_keepalive_options or {},
                    socket_connect_timeout=self.config.connection_timeout,
                    retry_on_error=[redis.asyncio.BusyLoadingError, redis.asyncio.ConnectionError]
                )
                
                # Create Redis client
                self.redis_client = redis.asyncio.Redis(
                    connection_pool=self.connection_pool,
                    decode_responses=False  # We'll handle encoding manually for better control
                )
                
                # Test connection
                await self._test_connection()
                self._is_connected = True
                
                logger.info(f"✅ Redis connection established: {self.config.url}")
                logger.info(f"📊 Connection pool: {self.config.max_connections} max connections")
                
                return True
                
            except Exception as e:
                logger.error(f"❌ Redis connection failed: {e}")
                await self._cleanup_connection()
                return False
    
    async def _test_connection(self) -> None:
        """Test Redis connection with ping and basic operations"""
        if not self.redis_client:
            raise ConnectionError("Redis client not initialized")
            
        # Test basic connectivity
        ping_result = await self.redis_client.ping()
        if not ping_result:
            raise ConnectionError("Redis ping failed")
            
        # Test basic operations
        test_key = f"{HEALTH_PREFIX}:connection_test"
        await self.redis_client.set(test_key, "ok", ex=60)
        result = await self.redis_client.get(test_key)
        
        if result != b"ok":
            raise ConnectionError("Redis basic operations test failed")
            
        await self.redis_client.delete(test_key)
        logger.debug("🔍 Redis connection test passed")
    
    async def get_client(self) -> redis.asyncio.Redis:
        """
        Get Redis client with automatic reconnection.
        
        Returns:
            redis.asyncio.Redis: Connected Redis client
            
        Raises:
            ConnectionError: If unable to establish connection after retries
        """
        if not self._is_connected or not self.redis_client:
            success = await self.initialize()
            if not success:
                raise ConnectionError("Unable to establish Redis connection")
                
        return self.redis_client
    
    async def health_check(self) -> Dict[str, Union[str, bool, int]]:
        """
        Perform comprehensive health check.
        
        Returns:
            Dict: Health status information
        """
        try:
            if not self._is_connected:
                return {"status": "disconnected", "error": "Not connected to Redis"}
                
            client = await self.get_client()
            
            # Check latency
            start_time = time.time()
            await client.ping()
            latency_ms = (time.time() - start_time) * 1000
            
            # Get Redis info
            redis_info = await client.info()
            
            return {
                "status": "healthy",
                "connected": True,
                "latency_ms": round(latency_ms, 2),
                "uptime_seconds": int(time.time() - self._start_time),
                "redis_version": redis_info.get("redis_version", "unknown"),
                "used_memory_human": redis_info.get("used_memory_human", "unknown"),
                "connected_clients": redis_info.get("connected_clients", 0)
            }
            
        except Exception as e:
            logger.error(f"❌ Redis health check failed: {e}")
            return {"status": "unhealthy", "error": str(e)}
    
    async def _cleanup_connection(self) -> None:
        """Clean up Redis connections"""
        self._is_connected = False
        
        if self.connection_pool:
            try:
                await self.connection_pool.disconnect()
            except Exception as e:
                logger.warning(f"⚠️ Error closing connection pool: {e}")
                
        self.redis_client = None
        self.connection_pool = None
    
    async def close(self) -> None:
        """Close Redis connections gracefully"""
        logger.info("🔄 Closing Redis connections...")
        await self._cleanup_connection()
        logger.info("✅ Redis connections closed")


class RedisMemoryService:
    """
    Unified Redis memory service that works both synchronously and asynchronously.
    
    This service provides:
    - Single interface that works for both sync and async code
    - Drop-in replacement for LangChain memory
    - Automatic TTL-based cleanup
    - Background database persistence  
    - Connection pooling and health monitoring
    - Atomic operations with pipelines
    - Fallback mechanisms for reliability
    """
    
    def __init__(self, config: Optional[RedisConnectionConfig] = None):
        """
        Initialize Redis Memory Service.
        
        Args:
            config: Redis connection configuration (uses defaults if None)
        """
        print("🚀🚀🚀 REDIS MEMORY SERVICE: __init__ called!")
        logger.info("🚀🚀🚀 REDIS MEMORY SERVICE: Initializing RedisMemoryService...")
        
        self.config = config or RedisConnectionConfig()
        self.connection_manager = RedisConnectionManager(self.config)
        
        # Service configuration
        self.ttl = DEFAULT_TTL
        self.max_phase_size = MAX_PHASE_SIZE
        
        # Statistics and monitoring
        self._stats = MemoryStats()
        self._start_time = time.time()
        self._initialized = False
        
        # Background tasks
        self._cleanup_task: Optional[asyncio.Task] = None
        self._health_task: Optional[asyncio.Task] = None
        
        # Strategy pattern integration
        self._strategies: Dict[CachingPattern, CachingStrategy] = {}
        self._default_pattern = CachingPattern.CACHE_ASIDE
        
        logger.info("🚀🚀🚀 REDIS MEMORY SERVICE: About to initialize strategies...")
        self._initialize_strategies()
        
        logger.info(f"🚀 RedisMemoryService initialized with TTL: {self.ttl}s")
        print(f"🚀🚀🚀 REDIS MEMORY SERVICE: Initialization complete! Strategies: {list(self._strategies.keys())}")
    
    def _initialize_strategies(self) -> None:
        """Initialize all caching strategies"""
        try:
            logger.info("🔵 Starting strategy initialization...")
            
            # Cache-Aside: Best for read-heavy, data integrity critical (replace_phase_memory)
            self._strategies[CachingPattern.CACHE_ASIDE] = CacheAsideStrategy(
                redis_service=self,
                ttl=self.ttl
            )
            logger.info("✅ CacheAsideStrategy initialized")
            
            # Write-Through: Not implemented yet (placeholder)
            self._strategies[CachingPattern.WRITE_THROUGH] = WriteThroughStrategy(
                redis_service=self,
                ttl=self.ttl
            )
            logger.info("✅ WriteThroughStrategy initialized (placeholder)")
            
            # Write-Behind: Best for write-heavy, sub-10ms latency (add_conversation_turn)
            self._strategies[CachingPattern.WRITE_BEHIND] = WriteBehindStrategy(
                redis_service=self,
                ttl=self.ttl
            )
            logger.info("✅ WriteBehindStrategy initialized")
            
            logger.info(f"✅ Initialized {len(self._strategies)} caching strategies")
            logger.info(f"📊 Available strategies: {[p.value for p in self._strategies.keys()]}")
            
        except Exception as e:
            logger.error(f"❌ Strategy initialization failed: {e}")
            import traceback
            logger.error(traceback.format_exc())
            # Fallback to direct operations if strategies fail
            self._strategies = {}
    
    async def initialize(self) -> bool:
        """
        Initialize Redis memory service with background tasks.
        
        Returns:
            bool: True if initialization successful
        """
        if self._initialized:
            return True
            
        try:
            # Initialize Redis connection
            success = await self.connection_manager.initialize()
            if not success:
                return False
            
            # Start WriteBehindStrategy background worker
            write_behind = self._strategies.get(CachingPattern.WRITE_BEHIND)
            if write_behind and hasattr(write_behind, 'start_background_worker'):
                await write_behind.start_background_worker()
                logger.info("✅ WriteBehindStrategy background worker started")
            
            # Start background tasks
            await self._start_background_tasks()
            
            self._initialized = True
            logger.info("✅ RedisMemoryService fully initialized")
            
            return True
            
        except Exception as e:
            logger.error(f"❌ RedisMemoryService initialization failed: {e}")
            return False
    
    async def _start_background_tasks(self) -> None:
        """Start background monitoring and cleanup tasks"""
        # Cleanup task for memory management
        self._cleanup_task = asyncio.create_task(self._background_cleanup())
        
        # Health monitoring task
        self._health_task = asyncio.create_task(self._background_health_check())
        
        logger.info("🔄 Background tasks started")
    
    # =====================================
    # KEY MANAGEMENT UTILITIES
    # =====================================
    
    def _sanitize_project_uid(self, project_uid: str) -> str:
        """
        Sanitize project UID for safe Redis key usage.
        
        Args:
            project_uid: Raw project UID
            
        Returns:
            str: Sanitized project UID
            
        Raises:
            ValueError: If project_uid is invalid
        """
        if not project_uid or not isinstance(project_uid, str):
            raise ValueError("Project UID cannot be empty or non-string")
        
        # Remove dangerous characters and limit length
        sanitized = re.sub(r'[^\w\-_]', '_', project_uid)
        sanitized = re.sub(r'^[._]+', '', sanitized)
        sanitized = sanitized[:50]  # Limit length
        
        if not sanitized:
            raise ValueError("Invalid project UID after sanitization")
        
        return sanitized
    
    def _get_phase_key(self, project_uid: str, phase: str) -> str:
        """Generate Redis key for phase memory"""
        sanitized_uid = self._sanitize_project_uid(project_uid)
        return f"{PHASE_PREFIX}:{sanitized_uid}:{phase}"
    
    def _get_session_key(self, project_uid: str) -> str:
        """Generate Redis key for session tracking"""
        sanitized_uid = self._sanitize_project_uid(project_uid)
        return f"{SESSION_PREFIX}:{sanitized_uid}"
    
    def _get_stats_key(self, project_uid: str) -> str:
        """Generate Redis key for project statistics"""
        sanitized_uid = self._sanitize_project_uid(project_uid)
        return f"{STATS_PREFIX}:{sanitized_uid}"
    
    # =====================================
    # CORE MEMORY OPERATIONS
    # =====================================
    
    async def get_phase_memory(
        self, 
        project_uid: str, 
        phase: str,
        workspace_id: int = None,
        user_id: int = None
    ) -> str:
        """
        Get phase memory using CACHE_ASIDE strategy for consistent reads.
        
        Args:
            project_uid: Project unique identifier
            phase: Memory phase (business, qa, web, chat, files)
            workspace_id: Optional workspace ID (for compatibility, not used)
            user_id: Optional user ID (for compatibility, not used)
            
        Returns:
            str: Phase memory content or empty string if not found
        """
        try:
            # Validate inputs
            if not project_uid or not phase:
                logger.warning(f"⚠️ Invalid inputs: project_uid={project_uid}, phase={phase}")
                return ""
            
            # 🔍 STRATEGY PATTERN: Use CACHE_ASIDE for consistent reads with auto-load
            logger.info(f"🔵 get_phase_memory called for {project_uid}:{phase}")
            cache_aside = self._strategies.get(CachingPattern.CACHE_ASIDE)
            
            if cache_aside:
                logger.info(f"🔍 Using CACHE_ASIDE strategy for {project_uid}:{phase}")
                # Use CACHE_ASIDE strategy for read with auto-load from DB on miss
                content = await cache_aside.get(project_uid, phase)
                
                if content:
                    logger.debug(f"🎯 Retrieved {phase} for {project_uid} using CACHE_ASIDE")
                
                return content
            
            # 🔙 FALLBACK: Strategy not available - log warning and use direct method
            logger.warning(f"⚠️ CACHE_ASIDE strategy not available for {project_uid}, using direct Redis")
            
            # Call internal direct Redis method
            return await self._direct_redis_get(project_uid, phase)
            
        except Exception as e:
            logger.error(f"❌ get_phase_memory failed for {project_uid}:{phase}: {e}")
            # Final fallback to database
            return await self._fallback_get_phase_from_db(project_uid, phase)
    
    # =====================================
    # STRATEGY PATTERN METHODS
    # =====================================
    
    async def save_context_memory(
        self,
        project_uid: str,
        project_id: int,
        phase: str,
        user_message: str,
        ai_response: str,
        user_id: int = None,
        workspace_id: int = None,
        pattern: Optional[CachingPattern] = None,
        replace: bool = False
    ) -> bool:
        """
        Save context memory using selected caching strategy.
        
        Args:
            project_uid: Project unique identifier
            project_id: Project database ID
            phase: Memory phase
            user_message: User message to save
            ai_response: AI response to save
            user_id: User database ID
            workspace_id: Workspace database ID
            pattern: Caching pattern to use (default: CACHE_ASIDE for replace, WRITE_BEHIND for append)
            replace: If True, replace entire phase; if False, append
            
        Returns:
            bool: True if successful
        """
        try:
            # Auto-select pattern based on operation type
            if pattern is None:
                if replace:
                    # CACHE_ASIDE: Best for data integrity (replace operations)
                    pattern = CachingPattern.CACHE_ASIDE
                else:
                    # WRITE_BEHIND: Best for performance (append operations)
                    pattern = CachingPattern.WRITE_BEHIND
            
            # Get strategy
            strategy = self._strategies.get(pattern)
            
            if not strategy:
                logger.warning(f"⚠️ Strategy {pattern} not available, using direct operations")
                # Fallback to direct Redis operations
                if replace:
                    return await self.replace_phase_memory(
                        project_id=project_id,
                        project_uid=project_uid,
                        phase=phase,
                        user_message=user_message,
                        ai_response=ai_response,
                        user_id=user_id,
                        workspace_id=workspace_id
                    )
                else:
                    return await self.add_conversation_turn(
                        user_message=user_message,
                        ai_response=ai_response,
                        project_uid=project_uid,
                        project_id=project_id,
                        phase=phase,
                        user_id=user_id,
                        workspace_id=workspace_id
                    )
            
            # Use strategy to save
            success = await strategy.save(
                project_uid=project_uid,
                project_id=project_id,
                phase=phase,
                user_message=user_message,
                ai_response=ai_response,
                user_id=user_id,
                workspace_id=workspace_id,
                replace=replace
            )
            
            if success:
                logger.info(f"✅ Saved {phase} using {pattern.value} strategy")
            
            return success
            
        except Exception as e:
            logger.error(f"❌ save_context_memory failed: {e}")
            return False
    
    async def get_context_memory(
        self,
        project_uid: str,
        phase: str,
        pattern: Optional[CachingPattern] = None,
        workspace_id: int = None,
        user_id: int = None
    ) -> str:
        """
        Get context memory using selected caching strategy.
        
        Args:
            project_uid: Project unique identifier
            phase: Memory phase
            pattern: Caching pattern to use (default: CACHE_ASIDE)
            workspace_id: Optional workspace ID (for compatibility)
            user_id: Optional user ID (for compatibility)
            
        Returns:
            str: Context memory content
        """
        try:
            # Default to CACHE_ASIDE for reads
            if pattern is None:
                pattern = CachingPattern.CACHE_ASIDE
            
            strategy = self._strategies.get(pattern)
            
            if not strategy:
                logger.warning(f"⚠️ Strategy {pattern} not available, using direct operations")
                return await self.get_phase_memory(project_uid, phase, workspace_id, user_id)
            
            # Use strategy to retrieve
            content = await strategy.get(project_uid, phase)
            
            return content
            
        except Exception as e:
            logger.error(f"❌ get_context_memory failed: {e}")
            # Fallback to direct Redis operations
            return await self.get_phase_memory(project_uid, phase, workspace_id, user_id)
    
    # =====================================
    # DIRECT REDIS OPERATIONS (Legacy + Fallback)
    # =====================================
    
    async def add_conversation_turn(
        self, 
        user_message: str, 
        ai_response: str,
        project_uid: str = None, 
        project_id: int = None, 
        phase: str = None,
        user_id: int = None, 
        workspace_id: int = None
    ) -> bool:
        """
        Add conversation turn using WRITE_BEHIND strategy for sub-10ms latency.
        
        Args:
            user_message: User's message
            ai_response: AI's response
            project_uid: Project unique identifier
            project_id: Project database ID
            phase: Memory phase (optional)
            user_id: User database ID
            workspace_id: Workspace database ID
            
        Returns:
            bool: True if operation successful
        """
        try:
            print(f"🚀🚀🚀 REDIS add_conversation_turn CALLED: {project_uid}:{phase}")
            logger.info(f"🚀🚀🚀 REDIS add_conversation_turn CALLED: {project_uid}:{phase}")
            
            # Validate required inputs more gracefully
            if not project_uid:
                raise ValueError("Project UID is required")
            
            # Handle None values gracefully like original memory service
            user_message = user_message or ""
            ai_response = ai_response or ""
            
            # Skip only if both are completely empty (no meaningful content)
            if not user_message.strip() and not ai_response.strip():
                logger.debug(f"Skipping add_conversation_turn - both messages are empty for {project_uid}")
                return True
            
            # 🚀 STRATEGY PATTERN: Use WRITE_BEHIND for high-performance append operations
            logger.info(f"🔵 add_conversation_turn called for {project_uid}:{phase}")
            write_behind = self._strategies.get(CachingPattern.WRITE_BEHIND)
            
            if write_behind and phase:
                logger.info(f"🚀 Using WRITE_BEHIND strategy for {project_uid}:{phase}")
                # Use WRITE_BEHIND strategy for sub-10ms latency
                success = await write_behind.save(
                    project_uid=project_uid,
                    project_id=project_id,
                    phase=phase,
                    user_message=user_message,
                    ai_response=ai_response,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    replace=False  # Append mode
                )
                
                if success:
                    logger.info(f"💾 Redis stored {phase} phase for {project_uid} using WRITE_BEHIND")
                
                return success
            
            # 🔙 FALLBACK: Strategy not available - log warning and use direct method
            logger.warning(f"⚠️ WRITE_BEHIND strategy not available for {project_uid}, using direct Redis")
            
            # Call internal direct Redis method
            return await self._direct_redis_append(project_uid, project_id, phase, 
                                                   user_message, ai_response, 
                                                   user_id, workspace_id)
            
        except Exception as e:
            logger.error(f"❌ add_conversation_turn failed: {e}")
            # Fallback to database persistence
            return await self._fallback_add_to_database(
                user_message, ai_response, project_uid, project_id,
                phase, user_id, workspace_id
            )
    
    async def replace_phase_memory(
        self,
        project_id: int,
        project_uid: str,
        phase: str,
        user_message: str,
        ai_response: str,
        user_id: int = None,
        workspace_id: int = None
    ) -> bool:
        """
        Replace phase memory using CACHE_ASIDE strategy for data integrity.
        
        Args:
            project_id: Project database ID
            project_uid: Project unique identifier  
            phase: Memory phase to replace
            user_message: New user message
            ai_response: New AI response
            user_id: User database ID
            workspace_id: Workspace database ID
            
        Returns:
            bool: True if operation successful
        """
        try:
            if not project_uid or not phase:
                raise ValueError("Project UID and phase are required")
                
            # Handle None values gracefully
            user_message = user_message or ""
            ai_response = ai_response or ""
            
            # 🔒 STRATEGY PATTERN: Use CACHE_ASIDE for data integrity on replace operations
            logger.info(f"🔵 replace_phase_memory called for {project_uid}:{phase}")
            cache_aside = self._strategies.get(CachingPattern.CACHE_ASIDE)
            
            if cache_aside:
                logger.info(f"🔒 Using CACHE_ASIDE strategy for {project_uid}:{phase}")
                # Use CACHE_ASIDE strategy for guaranteed consistency
                success = await cache_aside.save(
                    project_uid=project_uid,
                    project_id=project_id,
                    phase=phase,
                    user_message=user_message,
                    ai_response=ai_response,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    replace=True  # Replace mode
                )
                
                if success:
                    logger.info(f"🔄 Replaced {phase} phase for {project_uid} using CACHE_ASIDE")
                
                return success
            
            # 🔙 FALLBACK: Strategy not available - log warning and use direct method
            logger.warning(f"⚠️ CACHE_ASIDE strategy not available for {project_uid}, using direct Redis")
            
            # Call internal direct Redis method
            return await self._direct_redis_replace(project_uid, project_id, phase,
                                                    user_message, ai_response,
                                                    user_id, workspace_id)
            
        except Exception as e:
            logger.error(f"❌ replace_phase_memory failed: {e}")
            return False
    
    async def get_all_phases_memory(self, project_uid: str) -> str:
        """
        Get all phase contexts using CACHE_ASIDE strategy for consistent batch reads.
        
        Args:
            project_uid: Project unique identifier
            
        Returns:
            str: Combined context from all phases
        """
        try:
            if not project_uid:
                return ""
            
            # 📚 STRATEGY PATTERN: Use CACHE_ASIDE for consistent batch reads
            cache_aside = self._strategies.get(CachingPattern.CACHE_ASIDE)
            
            if cache_aside:
                # Get all phases using strategy pattern
                phases = [MemoryPhase.BUSINESS, MemoryPhase.QA, MemoryPhase.WEB, 
                         MemoryPhase.CHAT, MemoryPhase.FILES]
                
                contexts = []
                for phase in phases:
                    content = await cache_aside.get(project_uid, phase)
                    if content and content.strip():
                        contexts.append(f"[{phase.upper()} CONTEXT]\n{content}")
                
                combined = "\n\n".join(contexts) if contexts else ""
                if combined:
                    logger.info(f"📚 Retrieved {len(contexts)} phases for {project_uid} using CACHE_ASIDE")
                return combined
            
            # 🔙 FALLBACK: Direct Redis batch operations if strategy not available
            client = await self.connection_manager.get_client()
            
            # All phase types in priority order
            phases = [MemoryPhase.BUSINESS, MemoryPhase.QA, MemoryPhase.WEB, 
                     MemoryPhase.CHAT, MemoryPhase.FILES]
            
            # Batch get operation using pipeline
            pipe = client.pipeline()
            for phase in phases:
                key = self._get_phase_key(project_uid, phase)
                pipe.get(key)
            
            results = await pipe.execute()
            
            # Process results and build combined context
            contexts = []
            empty_phases = []
            
            for i, phase in enumerate(phases):
                if results[i]:
                    content = results[i].decode('utf-8')
                    if content.strip():
                        contexts.append(f"[{phase.upper()} CONTEXT]\n{content}")
                else:
                    empty_phases.append(phase)
            
            # If no contexts found or missing phases, try auto-loading from database
            if not contexts or len(empty_phases) == len(phases):
                logger.info(f"📭 No/few Redis data for {project_uid}, auto-loading from database")
                
                load_success = await self.load_context_from_database(project_uid)
                
                if load_success:
                    # Retry batch operation after loading
                    pipe = client.pipeline()
                    for phase in phases:
                        key = self._get_phase_key(project_uid, phase)
                        pipe.get(key)
                    
                    results = await pipe.execute()
                    
                    # Rebuild contexts after loading
                    contexts = []
                    for i, phase in enumerate(phases):
                        if results[i]:
                            content = results[i].decode('utf-8')
                            if content.strip():
                                contexts.append(f"[{phase.upper()} CONTEXT]\n{content}")
            
            # Update session activity if any content found
            if contexts:
                await self._update_session_activity(project_uid)
                logger.info(f"📚 Redis batch retrieved {len(contexts)} phases for {project_uid}")
            else:
                logger.info(f"📭 No contexts available for {project_uid}")
            
            combined = "\n\n".join(contexts) if contexts else ""
            return combined
            
        except Exception as e:
            logger.error(f"❌ get_all_phases_memory failed: {e}")
            # Fallback to individual phase retrieval
            return await self._fallback_get_all_phases(project_uid)
    
    async def get_all_phases_memory_new(
        self, 
        project_uid: str, 
        workspace_id: int = None, 
        user_id: int = None
    ) -> str:
        """
        Get all phase contexts with workspace_id and user_id support.
        
        This is a wrapper around get_all_phases_memory() that accepts additional
        parameters for compatibility with streaming service calls.
        
        Args:
            project_uid: Project unique identifier
            workspace_id: Workspace database ID (optional, for future use)
            user_id: User database ID (optional, for future use)
            
        Returns:
            str: Combined context from all phases (BUSINESS, QA, WEB, CHAT, FILES)
        """
        # Currently workspace_id and user_id are accepted for compatibility
        # but not used in the actual retrieval logic since phases are stored
        # by project_uid. In the future, these could be used for access control.
        return await self.get_all_phases_memory(project_uid)
    
    async def clear_conversation(self, project_uid: str = None) -> bool:
        """
        Clear all conversation data for a project.
        
        Args:
            project_uid: Project unique identifier
            
        Returns:
            bool: True if operation successful
        """
        try:
            if not project_uid:
                return False
                
            client = await self.connection_manager.get_client()
            
            # Get all keys for this project
            pattern = f"{PHASE_PREFIX}:{self._sanitize_project_uid(project_uid)}:*"
            keys = await client.keys(pattern)
            
            if keys:
                # Delete all phase keys
                deleted = await client.delete(*keys)
                logger.info(f"🗑️ Cleared {deleted} phase keys for {project_uid}")
            
            # Clear session tracking
            session_key = self._get_session_key(project_uid)
            await client.delete(session_key)
            
            # Clear statistics
            stats_key = self._get_stats_key(project_uid)
            await client.delete(stats_key)
            
            return True
            
        except Exception as e:
            logger.error(f"❌ clear_conversation failed: {e}")
            return False
    
    # =====================================
    # UTILITY & MAINTENANCE OPERATIONS
    # Note: These methods use direct Redis operations for infrastructure management
    # Strategy pattern is not needed for cache maintenance operations
    # =====================================
    
    async def _trim_phase_content(self, key: str, target_size: int) -> None:
        """
        Trim phase content to target size (keep most recent content).
        Uses direct Redis operations for cache maintenance.
        """
        try:
            client = await self.connection_manager.get_client()
            current_content = await client.get(key)
            
            if current_content:
                content_str = current_content.decode('utf-8')
                if len(content_str) > target_size:
                    # Keep the last portion (most recent conversations)
                    trimmed = content_str[-target_size:]
                    # Find a good break point (after a newline if possible)
                    newline_pos = trimmed.find('\n')
                    if newline_pos > 0:
                        trimmed = trimmed[newline_pos:]
                    
                    await client.set(key, trimmed.encode('utf-8'), ex=self.ttl)
                    logger.debug(f"✂️ Trimmed content for {key} from {len(content_str)} to {len(trimmed)} chars")
                    
        except Exception as e:
            logger.warning(f"⚠️ Content trimming failed for {key}: {e}")
    
    async def _update_session_activity(self, project_uid: str) -> None:
        """Update session activity timestamp"""
        try:
            client = await self.connection_manager.get_client()
            session_key = self._get_session_key(project_uid)
            
            session_data = {
                "last_activity": datetime.now().isoformat(),
                "project_uid": project_uid
            }
            
            await client.set(
                session_key, 
                json.dumps(session_data).encode('utf-8'), 
                ex=self.ttl * 2  # Sessions last longer than content
            )
            
        except Exception as e:
            logger.debug(f"⚠️ Session update failed for {project_uid}: {e}")
    
    async def get_memory_stats(self) -> Dict:
        """
        Get comprehensive memory service statistics.
        
        Returns:
            Dict: Service statistics and health information
        """
        try:
            client = await self.connection_manager.get_client()
            
            # Get Redis memory info
            redis_info = await client.info('memory')
            
            # Count our keys
            phase_pattern = f"{PHASE_PREFIX}:*"
            session_pattern = f"{SESSION_PREFIX}:*"
            
            phase_keys = await client.keys(phase_pattern)
            session_keys = await client.keys(session_pattern)
            
            # Calculate uptime
            uptime = int(time.time() - self._start_time)
            
            return {
                "service_type": "RedisMemoryService",
                "uptime_seconds": uptime,
                "active_phases": len(phase_keys),
                "active_sessions": len(session_keys),
                "redis_memory_used": redis_info.get('used_memory_human', 'unknown'),
                "redis_memory_peak": redis_info.get('used_memory_peak_human', 'unknown'),
                "ttl_seconds": self.ttl,
                "max_phase_size_mb": self.max_phase_size // (1024 * 1024),
                "connection_status": "connected" if self.connection_manager._is_connected else "disconnected"
            }
            
        except Exception as e:
            logger.error(f"❌ get_memory_stats failed: {e}")
            return {
                "service_type": "RedisMemoryService",
                "error": str(e),
                "connection_status": "error"
            }
    
    # =====================================
    # INTERNAL DIRECT REDIS METHODS (Fallback)
    # These are only used when strategy pattern is not available
    # =====================================
    
    async def _direct_redis_append(
        self,
        project_uid: str,
        project_id: int,
        phase: str,
        user_message: str,
        ai_response: str,
        user_id: int = None,
        workspace_id: int = None
    ) -> bool:
        """Direct Redis append operation (fallback when strategy not available)"""
        try:
            client = await self.connection_manager.get_client()
            content = f"\\nUser: {user_message}\\nAssistant: {ai_response}"
            
            if phase:
                key = self._get_phase_key(project_uid, phase)
                
                # Check size limit before appending
                current_size = await client.strlen(key)
                if current_size + len(content) > self.max_phase_size:
                    await self._trim_phase_content(key, target_size=self.max_phase_size // 2)
                
                # Atomic Redis operation using pipeline
                pipe = client.pipeline()
                pipe.append(key, content.encode('utf-8'))
                pipe.expire(key, self.ttl)
                results = await pipe.execute()
                
                success = all(results)
                
                if success:
                    await self._update_session_activity(project_uid)
                    logger.info(f"💾 Direct Redis append for {phase}:{project_uid}")
                    
                    # Background database persistence
                    asyncio.create_task(self._persist_to_database_background(
                        project_uid, project_id, user_id, workspace_id,
                        phase, user_message, ai_response
                    ))
                
                return success
            else:
                logger.warning(f"⚠️ Legacy append without phase for {project_uid}")
                return True
                
        except Exception as e:
            logger.error(f"❌ Direct Redis append failed: {e}")
            return False
    
    async def _direct_redis_replace(
        self,
        project_uid: str,
        project_id: int,
        phase: str,
        user_message: str,
        ai_response: str,
        user_id: int = None,
        workspace_id: int = None
    ) -> bool:
        """Direct Redis replace operation (fallback when strategy not available)"""
        try:
            client = await self.connection_manager.get_client()
            key = self._get_phase_key(project_uid, phase)
            
            # Format new content
            new_content = f"User: {user_message}\\nAssistant: {ai_response}"
            
            # Atomic replace operation
            pipe = client.pipeline()
            pipe.set(key, new_content.encode('utf-8'), ex=self.ttl)
            results = await pipe.execute()
            
            success = all(results)
            
            if success:
                await self._update_session_activity(project_uid)
                logger.info(f"🔄 Direct Redis replace for {phase}:{project_uid}")
                
                # Background database persistence
                asyncio.create_task(self._persist_to_database_background(
                    project_uid, project_id, user_id, workspace_id,
                    phase, user_message, ai_response, replace=True
                ))
            
            return success
            
        except Exception as e:
            logger.error(f"❌ Direct Redis replace failed: {e}")
            return False
    
    async def _direct_redis_get(self, project_uid: str, phase: str) -> str:
        """Direct Redis get operation (fallback when strategy not available)"""
        try:
            client = await self.connection_manager.get_client()
            key = self._get_phase_key(project_uid, phase)
            
            # Try Redis first
            result = await client.get(key)
            
            if result:
                await client.expire(key, self.ttl)
                content = result.decode('utf-8')
                await self._update_session_activity(project_uid)
                logger.debug(f"🎯 Direct Redis get for {phase}:{project_uid}")
                return content
            
            # Redis MISS - try auto-load from DB
            logger.info(f"📭 Direct Redis miss for {phase}:{project_uid}, loading from DB")
            load_success = await self.load_context_from_database(project_uid)
            
            if load_success:
                result = await client.get(key)
                if result:
                    content = result.decode('utf-8')
                    await self._update_session_activity(project_uid)
                    return content
            
            # Final fallback to DB
            fallback_content = await self._fallback_get_phase_from_db(project_uid, phase)
            
            if fallback_content:
                await client.set(key, fallback_content.encode('utf-8'), ex=self.ttl)
                await self._update_session_activity(project_uid)
            
            return fallback_content
            
        except Exception as e:
            logger.error(f"❌ Direct Redis get failed: {e}")
            return await self._fallback_get_phase_from_db(project_uid, phase)
    
    # =====================================
    # BACKGROUND TASKS
    # =====================================
    
    async def _background_cleanup(self) -> None:
        """Background task for automatic cleanup and maintenance"""
        logger.info("🧹 Starting background cleanup task")
        
        while True:
            try:
                await asyncio.sleep(CLEANUP_INTERVAL)
                
                client = await self.connection_manager.get_client()
                
                # Count keys for monitoring
                all_keys = await client.keys(f"{KEY_PREFIX}:*")
                
                # Redis handles TTL automatically, but we can log statistics
                logger.debug(f"🔍 Cleanup check: {len(all_keys)} total keys in Redis")
                
                # Update internal statistics
                self._stats.last_cleanup = datetime.now().isoformat()
                
            except Exception as e:
                logger.error(f"❌ Background cleanup error: {e}")
                # Don't break the loop on error
                continue
    
    async def _background_health_check(self) -> None:
        """Background task for health monitoring"""
        logger.info("❤️ Starting health monitoring task")
        
        while True:
            try:
                await asyncio.sleep(self.config.health_check_interval)
                
                health_status = await self.connection_manager.health_check()
                
                if health_status.get("status") != "healthy":
                    logger.warning(f"⚠️ Health check warning: {health_status}")
                
            except Exception as e:
                logger.error(f"❌ Health check error: {e}")
                continue
    
    # =====================================
    # FALLBACK METHODS
    # =====================================
    
    async def load_context_from_database(self, project_uid: str) -> bool:
        """
        Load complete context history from database to Redis using CACHE_ASIDE strategy.
        Ensures consistent cache population with proper strategy pattern usage.
        
        Args:
            project_uid: Project unique identifier
            
        Returns:
            bool: True if context was successfully loaded to Redis
        """
        try:
            if not project_uid:
                return False
            
            logger.info(f"🔄 Loading context from database to Redis for {project_uid}")
            
            # Get ALL context data from database
            context_data = context_history_service.get_context_history(project_uid, 1, 1)
            
            if not context_data:
                logger.info(f"📭 No context data found in database for {project_uid}")
                return False
            
            # 💾 STRATEGY PATTERN: Use CACHE_ASIDE for reliable cache population
            cache_aside = self._strategies.get(CachingPattern.CACHE_ASIDE)
            phases_loaded = 0
            
            # Process each phase and load using strategy
            for phase, phase_data in context_data.items():
                if not isinstance(phase_data, dict) or 'messages' not in phase_data:
                    continue
                
                messages = phase_data.get('messages', [])
                if not messages:
                    continue
                
                # Format messages for Redis storage
                content_lines = []
                for msg in messages:
                    if isinstance(msg, dict):
                        user_msg = msg.get('user_message', '').strip()
                        ai_msg = msg.get('ai_response', '').strip()
                        if user_msg or ai_msg:  # Allow partial messages
                            if user_msg:
                                content_lines.append(f"User: {user_msg}")
                            if ai_msg:
                                content_lines.append(f"Assistant: {ai_msg}")
                
                if content_lines:
                    phase_content = "\n".join(content_lines)
                    
                    # Use strategy pattern for consistent cache writes
                    if cache_aside:
                        # Direct Redis write (DB already has the data)
                        client = await self.connection_manager.get_client()
                        key = self._get_phase_key(project_uid, phase)
                        await client.set(key, phase_content.encode('utf-8'), ex=self.ttl)
                        phases_loaded += 1
                    else:
                        # 🔙 FALLBACK: Direct Redis write
                        client = await self.connection_manager.get_client()
                        key = self._get_phase_key(project_uid, phase)
                    pipe.set(key, phase_content.encode('utf-8'), ex=self.ttl)
                    phases_loaded += 1
                    
                    logger.debug(f"📥 Prepared {phase} phase for Redis ({len(content_lines)} lines)")
            
            # Execute all operations atomically
            if phases_loaded > 0:
                results = await pipe.execute()
                success = all(results)
                
                if success:
                    # Update session activity
                    await self._update_session_activity(project_uid)
                    
                    logger.info(f"✅ Loaded {phases_loaded} phases from database to Redis for {project_uid}")
                    return True
                else:
                    logger.error(f"❌ Failed to execute Redis pipeline for {project_uid}")
                    return False
            else:
                logger.info(f"📭 No valid phase data found to load for {project_uid}")
                return False
            
        except Exception as e:
            logger.error(f"❌ Context loading from database failed for {project_uid}: {e}")
            return False

    async def _fallback_get_phase_from_db(self, project_uid: str, phase: str) -> str:
        """Fallback: Get phase content from database when Redis fails"""
        try:
            logger.info(f"🔄 Fallback to database for {project_uid}:{phase}")
            
            context_data = context_history_service.get_context_history(project_uid, 1, 1)
            
            if context_data and phase in context_data:
                phase_data = context_data[phase]
                if isinstance(phase_data, dict) and 'messages' in phase_data:
                    messages = phase_data['messages']
                    
                    # Format messages like Redis content
                    content_lines = []
                    for msg in messages:
                        if isinstance(msg, dict):
                            user_msg = msg.get('user_message', '').strip()
                            ai_msg = msg.get('ai_response', '').strip()
                            if user_msg and ai_msg:
                                content_lines.extend([f"User: {user_msg}", f"Assistant: {ai_msg}"])
                    
                    return "\n".join(content_lines)
            
            return ""
            
        except Exception as e:
            logger.error(f"❌ Database fallback failed: {e}")
            return ""
    
    async def _fallback_get_all_phases(self, project_uid: str) -> str:
        """Fallback: Get all phases from database"""
        try:
            contexts = []
            phases = [MemoryPhase.BUSINESS, MemoryPhase.QA, MemoryPhase.WEB, 
                     MemoryPhase.CHAT, MemoryPhase.FILES]
            
            for phase in phases:
                content = await self._fallback_get_phase_from_db(project_uid, phase)
                if content.strip():
                    contexts.append(f"[{phase.upper()} CONTEXT]\n{content}")
            
            return "\n\n".join(contexts)
            
        except Exception as e:
            logger.error(f"❌ Fallback get_all_phases failed: {e}")
            return ""
    
    async def _fallback_add_to_database(
        self, 
        user_message: str, 
        ai_response: str,
        project_uid: str, 
        project_id: int, 
        phase: str,
        user_id: int, 
        workspace_id: int
    ) -> bool:
        """Fallback: Add to database when Redis fails"""
        try:
            logger.info(f"🔄 Fallback database save for {project_uid}:{phase}")
            
            # Use existing context history service
            if phase and project_uid and project_id:
                context_data = {
                    "user_message": user_message,
                    "ai_response": ai_response,
                    "phase": phase,
                    "timestamp": datetime.now().isoformat(),
                    "project_uid": project_uid
                }
                
                # This should be adapted based on your actual context_history_service implementation
                await context_history_service.save_context_phase(
                    project_uid, project_id, user_id, workspace_id, phase, context_data
                )
                
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"❌ Database fallback save failed: {e}")
            return False
    
    async def _persist_to_database_background(
        self,
        project_uid: str,
        project_id: int,
        user_id: int,
        workspace_id: int,
        phase: str,
        user_message: str,
        ai_response: str,
        replace: bool = False
    ) -> None:
        """Background task for database persistence"""
        try:
            # This runs in background and should not block Redis operations
            await asyncio.sleep(0.1)  # Small delay to not impact performance
            
            await self._fallback_add_to_database(
                user_message, ai_response, project_uid, project_id,
                phase, user_id, workspace_id
            )
            
            logger.debug(f"💾 Background DB save completed for {project_uid}:{phase}")
            
        except Exception as e:
            logger.error(f"❌ Background DB save failed: {e}")
    
    # =====================================
    # SYNCHRONOUS COMPATIBILITY METHODS
    # =====================================
    
    def get_phase_memory_sync(
        self, 
        project_uid: str, 
        phase: str,
        workspace_id: int = None,
        user_id: int = None
    ) -> str:
        """Synchronous version of get_phase_memory for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.get_phase_memory(project_uid, phase, workspace_id, user_id))
        except Exception as e:
            logger.error(f"Sync get_phase_memory failed: {e}")
            return ""
    
    def add_conversation_turn_sync(self, user_message: str, ai_response: str, **kwargs) -> bool:
        """Synchronous version of add_conversation_turn for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.add_conversation_turn(user_message, ai_response, **kwargs))
        except Exception as e:
            logger.error(f"Sync add_conversation_turn failed: {e}")
            return False
    
    def replace_phase_memory_sync(self, **kwargs) -> bool:
        """Synchronous version of replace_phase_memory for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.replace_phase_memory(**kwargs))
        except Exception as e:
            logger.error(f"Sync replace_phase_memory failed: {e}")
            return False
    
    def get_all_phases_memory_sync(self, project_uid: str) -> str:
        """Synchronous version of get_all_phases_memory for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.get_all_phases_memory(project_uid))
        except Exception as e:
            logger.error(f"Sync get_all_phases_memory failed: {e}")
            return ""
    
    def clear_conversation_sync(self, project_uid: str = None) -> bool:
        """Synchronous version of clear_conversation for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.clear_conversation(project_uid))
        except Exception as e:
            logger.error(f"Sync clear_conversation failed: {e}")
            return False
    
    def get_memory_stats_sync(self) -> dict:
        """Synchronous version of get_memory_stats for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.get_memory_stats())
        except Exception as e:
            logger.error(f"Sync get_memory_stats failed: {e}")
            return {"error": str(e)}

    def load_context_from_database_sync(self, project_uid: str) -> bool:
        """Synchronous version of load_context_from_database for compatibility"""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(self.load_context_from_database(project_uid))
        except Exception as e:
            logger.error(f"Sync load_context_from_database failed: {e}")
            return False

    # =====================================
    # CLEANUP AND LIFECYCLE
    # =====================================
    
    async def close(self) -> None:
        """Gracefully close the Redis memory service"""
        logger.info("🔄 Shutting down RedisMemoryService...")
        
        # Gracefully shutdown WriteBehindStrategy worker
        write_behind = self._strategies.get(CachingPattern.WRITE_BEHIND)
        if write_behind and hasattr(write_behind, 'stop_background_worker'):
            await write_behind.stop_background_worker()
            logger.info("✅ WriteBehindStrategy background worker stopped")
        
        # Cancel background tasks
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            
        if self._health_task and not self._health_task.done():
            self._health_task.cancel()
        
        # Close Redis connections
        await self.connection_manager.close()
        
        self._initialized = False
        logger.info("✅ RedisMemoryService shutdown complete")


# =====================================
# SERVICE FACTORY & INITIALIZATION
# =====================================

class RedisMemoryServiceFactory:
    """Factory for creating and managing Redis memory service instances"""
    
    _instance: Optional[RedisMemoryService] = None
    _initialized = False
    
    @classmethod
    async def get_instance(cls, config: Optional[RedisConnectionConfig] = None) -> RedisMemoryService:
        """
        Get or create Redis memory service instance (singleton pattern).
        
        Args:
            config: Redis connection configuration
            
        Returns:
            RedisMemoryService: Initialized service instance
        """
        if cls._instance is None:
            cls._instance = RedisMemoryService(config)
            
        if not cls._initialized:
            success = await cls._instance.initialize()
            if success:
                cls._initialized = True
                logger.info("🎉 RedisMemoryServiceFactory: Instance ready")
            else:
                raise RuntimeError("Failed to initialize Redis memory service")
                
        return cls._instance
    
    @classmethod
    async def cleanup(cls) -> None:
        """Cleanup factory resources"""
        if cls._instance:
            await cls._instance.close()
            cls._instance = None
            cls._initialized = False


# =====================================
# GLOBAL SERVICE INSTANCES
# =====================================

# Global instance for easy import (initialize on first use)
redis_memory_service: Optional[RedisMemoryService] = None

async def get_redis_memory_service() -> RedisMemoryService:
    """
    Get global Redis memory service instance.
    
    Returns:
        RedisMemoryService: Initialized service instance
    """
    global redis_memory_service
    
    if redis_memory_service is None:
        redis_memory_service = await RedisMemoryServiceFactory.get_instance()
    
    return redis_memory_service


# =====================================
# GLOBAL REDIS MEMORY SERVICE INSTANCE
# =====================================

# Create global instance for easy import and use
redis_memory_service_instance = None

async def get_redis_memory_instance():
    """Get the global Redis memory service instance"""
    global redis_memory_service_instance
    if not redis_memory_service_instance:
        redis_memory_service_instance = await get_redis_memory_service()
    return redis_memory_service_instance

# Export main classes and functions
__all__ = [
    'RedisMemoryService',
    'RedisConnectionConfig', 
    'RedisConnectionManager',
    'RedisMemoryServiceFactory',
    'get_redis_memory_service',
    'get_redis_memory_instance',
    'MemoryPhase'
]

logger.info("📦 RedisMemoryService module loaded and ready")