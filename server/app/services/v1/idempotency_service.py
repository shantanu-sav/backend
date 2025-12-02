"""
Idempotency Service - Centralized idempotency management.

This service provides:
- Redis cache checking for recent requests (< 24 hours)
- Database fallback for historical requests (> 24 hours)
- Response caching and retrieval
- Idempotency key validation and lookup

Used by middleware and can be used directly by services for custom logic.
"""

import json
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import or_

from app.core.redis_client import RedisClient
from app.core.idempotency_store import IdempotencyStore
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace

logger = logging.getLogger(__name__)


class IdempotencyService:
    """
    Service for managing idempotent operations with Redis + Database fallback.
    
    Features:
    - Fast Redis cache lookup (< 24 hours)
    - Database fallback for historical tracking (> 24 hours)
    - Unified interface for all idempotency operations
    - Support for multiple entity types (projects, users, workspaces)
    
    Usage:
        service = IdempotencyService(db, redis_client)
        result = await service.check_request("proj_abc123", "create", request_body)
        if result["found"]:
            return result["response"]
    """
    
    def __init__(self, db: Session, redis_client: Optional[RedisClient] = None):
        """
        Initialize idempotency service.
        
        Args:
            db: SQLAlchemy database session
            redis_client: Optional RedisClient instance (creates new if not provided)
        """
        self.db = db
        self.redis_client = redis_client or RedisClient()
        self.idempotency_store = IdempotencyStore(self.redis_client)
    
    async def check_request(
        self,
        idempotency_key: str,
        operation: str,
        request_body: Dict[str, Any],
        check_database: bool = True
    ) -> Dict[str, Any]:
        """
        Check if request was already processed (Redis + Database).
        
        Flow:
        1. Check Redis cache (recent requests < 24h)
        2. If not found and check_database=True, check database
        3. Return result with source indicator
        
        Args:
            idempotency_key: Client-provided idempotency key
            operation: Operation name (e.g., "create", "update")
            request_body: Request body for hashing
            check_database: Whether to fallback to database check
        
        Returns:
            Dict with keys:
            - found: bool (True if request was processed before)
            - source: str ("redis", "database", or None)
            - response: Dict (cached response data)
            - metadata: Dict (age, processed_at, etc.)
        """
        # Generate cache key
        cache_key = self.idempotency_store.generate_key(
            project_uid=idempotency_key,
            operation=operation,
            request_body=request_body
        )
        
        # Step 1: Check Redis (fast, recent requests)
        cached = await self.idempotency_store.get_cached_response(cache_key)
        
        if cached and cached.get("state") == "completed":
            logger.info(f"✅ Redis cache hit: {cache_key}")
            return {
                "found": True,
                "source": "redis",
                "response": cached.get("response"),
                "metadata": {
                    "status_code": cached.get("status_code"),
                    "cached_at": cached.get("created_at"),
                    "age": "< 24 hours"
                }
            }
        
        # Step 2: Check Database (slower, historical requests)
        if check_database:
            db_result = await self._check_database_by_key(idempotency_key, operation)
            
            if db_result:
                logger.info(f"✅ Database fallback hit: {idempotency_key}")
                
                # Optionally re-cache in Redis for faster subsequent requests
                await self._recache_from_database(cache_key, db_result)
                
                return {
                    "found": True,
                    "source": "database",
                    "response": db_result["data"],
                    "metadata": {
                        "status_code": 200,
                        "processed_at": db_result["created_at"],
                        "age": db_result["age"],
                        "entity_type": db_result["entity_type"],
                        "entity_id": db_result["entity_id"]
                    }
                }
        
        # Step 3: Not found anywhere
        logger.info(f"❌ Cache miss: {cache_key} (new request)")
        return {
            "found": False,
            "source": None,
            "response": None,
            "metadata": None
        }
    
    async def _check_database_by_key(
        self,
        idempotency_key: str,
        operation: str
    ) -> Optional[Dict[str, Any]]:
        """
        Check database for historical idempotency records.
        
        Searches across projects, users, and workspaces tables.
        
        Args:
            idempotency_key: Idempotency key to search for
            operation: Operation type to help determine which table to check
        
        Returns:
            Dict with entity data if found, None otherwise
        """
        try:
            # Determine which tables to check based on operation
            if operation in ["create", "update", "delete", "clone"]:
                # Check projects table
                project = self.db.query(Project).filter_by(
                    idempotency_key=idempotency_key
                ).first()
                
                if project:
                    age_days = (datetime.utcnow() - project.created_at).days
                    return {
                        "entity_type": "project",
                        "entity_id": project.id,
                        "data": {
                            "project_uid": project.project_uid,
                            "name": project.name,
                            "workspace_id": project.workspace_id,
                            "creator_id": project.creator_id
                        },
                        "created_at": project.created_at.isoformat(),
                        "age": f"{age_days} days ago" if age_days > 0 else "today"
                    }
            
            # Check users table for user operations
            if operation in ["createuser", "update_user"]:
                user = self.db.query(User).filter_by(
                    idempotency_key=idempotency_key
                ).first()
                
                if user:
                    age_days = (datetime.utcnow() - user.created_at).days
                    return {
                        "entity_type": "user",
                        "entity_id": user.id,
                        "data": {
                            "user_id": user.id,
                            "email": user.email,
                            "display_name": user.display_name
                        },
                        "created_at": user.created_at.isoformat(),
                        "age": f"{age_days} days ago" if age_days > 0 else "today"
                    }
            
            # Check workspaces table for workspace operations
            if operation in ["create_workspace", "update_workspace"]:
                workspace = self.db.query(Workspace).filter_by(
                    idempotency_key=idempotency_key
                ).first()
                
                if workspace:
                    age_days = (datetime.utcnow() - workspace.created_at).days
                    return {
                        "entity_type": "workspace",
                        "entity_id": workspace.id,
                        "data": {
                            "workspace_id": workspace.id,
                            "name": workspace.name,
                            "slug": workspace.slug
                        },
                        "created_at": workspace.created_at.isoformat(),
                        "age": f"{age_days} days ago" if age_days > 0 else "today"
                    }
            
            return None
            
        except Exception as e:
            logger.error(f"Database lookup error for key {idempotency_key}: {e}")
            return None
    
    async def _recache_from_database(
        self,
        cache_key: str,
        db_result: Dict[str, Any]
    ) -> bool:
        """
        Re-cache database result in Redis for faster subsequent lookups.
        
        When a request older than 24h is found in database, cache it again
        in Redis so next retry within 24h will be faster.
        
        Args:
            cache_key: Redis cache key
            db_result: Database lookup result
        
        Returns:
            bool: True if successfully cached
        """
        try:
            await self.idempotency_store.cache_response(
                cache_key,
                db_result["data"],
                status_code=200
            )
            logger.debug(f"♻️ Re-cached from database: {cache_key}")
            return True
        except Exception as e:
            logger.warning(f"Failed to re-cache from database: {e}")
            return False
    
    async def store_idempotency_key(
        self,
        entity: Any,
        idempotency_key: str
    ) -> bool:
        """
        Store idempotency key in database entity for audit trail.
        
        Updates the entity's idempotency_key field and commits.
        
        Args:
            entity: Database model instance (Project, User, Workspace, etc.)
            idempotency_key: Idempotency key to store
        
        Returns:
            bool: True if successfully stored
        """
        try:
            if hasattr(entity, 'idempotency_key'):
                entity.idempotency_key = idempotency_key
                self.db.add(entity)
                self.db.commit()
                logger.debug(f"💾 Stored idempotency key in {entity.__class__.__name__}: {idempotency_key}")
                return True
            else:
                logger.warning(f"Entity {entity.__class__.__name__} has no idempotency_key field")
                return False
        except Exception as e:
            logger.error(f"Failed to store idempotency key: {e}")
            self.db.rollback()
            return False
    
    async def find_entity_by_key(
        self,
        idempotency_key: str
    ) -> Optional[Tuple[str, Any]]:
        """
        Find any entity (project, user, workspace) by idempotency key.
        
        Searches across all tables with idempotency_key column.
        
        Args:
            idempotency_key: Idempotency key to search for
        
        Returns:
            Tuple of (entity_type, entity_instance) if found, None otherwise
        """
        try:
            # Check projects
            project = self.db.query(Project).filter_by(
                idempotency_key=idempotency_key
            ).first()
            if project:
                return ("project", project)
            
            # Check users
            user = self.db.query(User).filter_by(
                idempotency_key=idempotency_key
            ).first()
            if user:
                return ("user", user)
            
            # Check workspaces
            workspace = self.db.query(Workspace).filter_by(
                idempotency_key=idempotency_key
            ).first()
            if workspace:
                return ("workspace", workspace)
            
            return None
            
        except Exception as e:
            logger.error(f"Error finding entity by key {idempotency_key}: {e}")
            return None
    
    async def get_statistics(self) -> Dict[str, Any]:
        """
        Get idempotency statistics for monitoring.
        
        Returns:
            Dict with Redis stats and database counts
        """
        try:
            # Get Redis stats
            redis_stats = await self.idempotency_store.get_stats()
            
            # Get database counts
            projects_with_keys = self.db.query(Project).filter(
                Project.idempotency_key.isnot(None)
            ).count()
            
            users_with_keys = self.db.query(User).filter(
                User.idempotency_key.isnot(None)
            ).count()
            
            workspaces_with_keys = self.db.query(Workspace).filter(
                Workspace.idempotency_key.isnot(None)
            ).count()
            
            return {
                "redis": redis_stats,
                "database": {
                    "projects_with_keys": projects_with_keys,
                    "users_with_keys": users_with_keys,
                    "workspaces_with_keys": workspaces_with_keys,
                    "total": projects_with_keys + users_with_keys + workspaces_with_keys
                }
            }
            
        except Exception as e:
            logger.error(f"Failed to get idempotency statistics: {e}")
            return {
                "error": str(e)
            }
    
    async def cleanup_old_keys(self, days: int = 90) -> int:
        """
        Clean up old idempotency keys from database (optional maintenance).
        
        Removes idempotency_key values older than specified days.
        Note: This is optional - keys can stay forever for audit purposes.
        
        Args:
            days: Remove keys older than this many days
        
        Returns:
            int: Number of keys cleaned up
        """
        try:
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            count = 0
            
            # Clean projects
            count += self.db.query(Project).filter(
                Project.idempotency_key.isnot(None),
                Project.created_at < cutoff_date
            ).update({"idempotency_key": None}, synchronize_session=False)
            
            # Clean users
            count += self.db.query(User).filter(
                User.idempotency_key.isnot(None),
                User.created_at < cutoff_date
            ).update({"idempotency_key": None}, synchronize_session=False)
            
            # Clean workspaces
            count += self.db.query(Workspace).filter(
                Workspace.idempotency_key.isnot(None),
                Workspace.created_at < cutoff_date
            ).update({"idempotency_key": None}, synchronize_session=False)
            
            self.db.commit()
            
            logger.info(f"🧹 Cleaned up {count} old idempotency keys (> {days} days)")
            return count
            
        except Exception as e:
            logger.error(f"Failed to cleanup old keys: {e}")
            self.db.rollback()
            return 0
