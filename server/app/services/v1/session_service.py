"""
Session management service for handling session lifecycle in Redis.

This service provides CRUD operations for sessions used in the event-driven
streaming architecture.
"""

import time
import json
import logging
from typing import Optional, Dict
from app.core.redis_client import get_redis
from app.schemas.v1.session import SessionStatus, SessionCreate, SessionData

logger = logging.getLogger(__name__)


class SessionService:
    """Service for managing generation sessions in Redis"""
    
    SESSION_TTL = 3600  # 1 hour in seconds
    SESSION_PREFIX = "session"
    
    @staticmethod
    async def create_session(
        session_data: SessionCreate,
        job_id: Optional[str] = None
    ) -> SessionData:
        """
        Create a new session in Redis.
        
        Args:
            session_data: Session creation data
            job_id: Optional ARQ job ID
            
        Returns:
            SessionData object with created session info
        """
        redis = await get_redis()
        
        current_time = time.time()
        session_key = f"{SessionService.SESSION_PREFIX}:{session_data.project_uid}"
        
        # Check if session already exists
        existing = await redis.exists(session_key)
        if existing:
            logger.warning(f"⚠️ Overwriting existing session: {session_data.project_uid}")
            # Don't raise error - allow overwrite for new generation on same project
        
        # Prepare session data
        session_dict = {
            "project_uid": session_data.project_uid,
            "status": SessionStatus.QUEUED.value,
            "user_id": str(session_data.user_id),
            "workspace_id": str(session_data.workspace_id),
            "job_id": job_id or "",
            "model": session_data.model,
            "created_at": str(current_time),
            "updated_at": str(current_time),
            "last_event_id": "0-0",
            "progress": "0",
            "token_count": "0",
            "error": "",
            "metadata": json.dumps({
                "prompt": session_data.prompt,  # Store FULL prompt (not truncated)
                "is_chat": session_data.is_chat
            })
        }
        
        # Store in Redis
        await redis.hset(session_key, mapping=session_dict)
        await redis.expire(session_key, SessionService.SESSION_TTL)
        
        logger.info(f"✅ Session created: {session_data.project_uid} for user {session_data.user_id}")
        
        return SessionData(
            project_uid=session_data.project_uid,
            status=SessionStatus.QUEUED,
            user_id=session_data.user_id,
            workspace_id=session_data.workspace_id,
            job_id=job_id,
            model=session_data.model,
            created_at=current_time,
            updated_at=current_time,
            last_event_id="0-0",
            progress=0,
            token_count=0,
            metadata={"prompt": session_data.prompt, "is_chat": session_data.is_chat}  # Store FULL prompt
        )
    
    @staticmethod
    async def get_session(project_uid: str) -> Optional[SessionData]:
        """
        Retrieve session from Redis.
        
        Args:
            project_uid: Project UID (used as session identifier)
            
        Returns:
            SessionData if found, None otherwise
        """
        redis = await get_redis()
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        session_dict = await redis.hgetall(session_key)
        
        if not session_dict:
            logger.warning(f"⚠️ Session not found: {project_uid}")
            return None
        
        try:
            metadata = json.loads(session_dict.get("metadata", "{}"))
        except json.JSONDecodeError:
            metadata = {}
        
        return SessionData(
            project_uid=session_dict["project_uid"],
            status=SessionStatus(session_dict["status"]),
            user_id=int(session_dict["user_id"]),
            workspace_id=int(session_dict["workspace_id"]),
            job_id=session_dict.get("job_id") or None,
            model=session_dict.get("model", "claude"),
            created_at=float(session_dict["created_at"]),
            updated_at=float(session_dict["updated_at"]),
            last_event_id=session_dict.get("last_event_id", "0-0"),
            progress=int(session_dict.get("progress", 0)),
            token_count=int(session_dict.get("token_count", 0)),
            error=session_dict.get("error") or None,
            metadata=metadata
        )
    
    @staticmethod
    async def update_status(
        project_uid: str,
        status: SessionStatus,
        error: Optional[str] = None
    ) -> bool:
        """
        Update session status.
        
        Args:
            project_uid: Project UID (session identifier)
            status: New status
            error: Optional error message
            
        Returns:
            True if updated successfully
        """
        redis = await get_redis()
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        update_data = {
            "status": status.value,
            "updated_at": str(time.time())
        }
        
        if error:
            update_data["error"] = error
        
        await redis.hset(session_key, mapping=update_data)
        
        logger.info(f"📝 Session {project_uid} status updated: {status.value}")
        return True
    
    @staticmethod
    async def update_progress(
        project_uid: str,
        progress: int,
        token_count: int,
        last_event_id: str
    ) -> bool:
        """
        Update session progress metrics.
        
        Args:
            project_uid: Project UID (session identifier)
            progress: Progress percentage (0-100)
            token_count: Total tokens generated
            last_event_id: Last event ID from Redis Stream
            
        Returns:
            True if updated successfully
        """
        redis = await get_redis()
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        await redis.hset(session_key, mapping={
            "progress": str(progress),
            "token_count": str(token_count),
            "last_event_id": last_event_id,
            "updated_at": str(time.time())
        })
        
        return True
    
    @staticmethod
    async def session_exists(project_uid: str) -> bool:
        """Check if session exists in Redis"""
        redis = await get_redis()
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        return await redis.exists(session_key) > 0
    
    @staticmethod
    async def verify_ownership(project_uid: str, user_id: int) -> bool:
        """
        Verify that user owns the session.
        
        Args:
            project_uid: Project UID (session identifier)
            user_id: User ID to verify
            
        Returns:
            True if user owns the session
        """
        session = await SessionService.get_session(project_uid)
        if not session:
            return False
        return session.user_id == user_id
    
    @staticmethod
    async def delete_session(project_uid: str) -> bool:
        """
        Delete session and associated data from Redis.
        
        Args:
            project_uid: Project UID (session identifier)
            
        Returns:
            True if deleted successfully
        """
        redis = await get_redis()
        
        # Delete session data
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        events_key = f"events:{project_uid}"
        stop_key = f"stop:{project_uid}"
        
        await redis.delete(session_key, events_key, stop_key)
        
        logger.info(f"🗑️ Session deleted: {project_uid}")
        return True

