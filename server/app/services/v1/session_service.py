"""
Session management service for handling session lifecycle in Redis.

This service provides CRUD operations for sessions used in the event-driven
streaming architecture.
"""

import time
import json
import logging
from typing import Optional, Dict, Any
from app.core.redis_client import get_redis
from app.schemas.v1.session import SessionStatus, SessionCreate, SessionData, CheckpointStatus
from app.models.project import Project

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
        # Use custom session_id if provided, otherwise use project_uid
        session_key = f"{SessionService.SESSION_PREFIX}:{session_data.session_id or session_data.project_uid}"
        
        # Check if session already exists
        existing = await redis.exists(session_key)
        if existing:
            logger.warning(f"⚠️ Overwriting existing session: {session_data.project_uid}")
            # Delete old session to ensure clean overwrite
            await redis.delete(session_key)
        
        # Prepare session data
        session_dict = {
            "project_uid": session_data.project_uid,
            "status": SessionStatus.QUEUED.value,
            "user_id": str(session_data.user_id),
            "workspace_id": str(session_data.workspace_id),
            "job_id": job_id or "",
            "created_at": str(current_time),
            "updated_at": str(current_time),
            "last_event_id": "0-0",
            "progress": "0",
            "token_count": "0",
            "error": "",
            "current_phase": session_data.current_phase or "",
            "current_step": session_data.current_step or "",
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
            created_at=current_time,
            updated_at=current_time,
            last_event_id="0-0",
            progress=0,
            token_count=0,
            current_phase=session_data.current_phase,
            current_step=session_data.current_step,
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
            created_at=float(session_dict["created_at"]),
            updated_at=float(session_dict["updated_at"]),
            last_event_id=session_dict.get("last_event_id", "0-0"),
            progress=int(session_dict.get("progress", 0)),
            token_count=int(session_dict.get("token_count", 0)),
            error=session_dict.get("error") or None,
            current_phase=session_dict.get("current_phase") or None,
            current_step=session_dict.get("current_step") or None,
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
    async def get_status(project_uid: str) -> Optional[SessionStatus]:
        """
        Get current session status.
        
        Args:
            project_uid: Project UID (session identifier)
            
        Returns:
            SessionStatus if found, None if session doesn't exist
        """
        redis = await get_redis()
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        status_str = await redis.hget(session_key, "status")
        
        if not status_str:
            logger.warning(f"⚠️ Session status not found for: {project_uid}")
            return None
        
        try:
            return SessionStatus(status_str)
        except ValueError:
            logger.error(f"❌ Invalid session status value: {status_str}")
            return None
    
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
    async def update_session_job_id(project_uid: str, job_id: str) -> bool:
        """
        Update session with job_id after job is enqueued.
        
        Args:
            project_uid: Project UID (session identifier)
            job_id: ARQ job ID
            
        Returns:
            True if updated successfully
        """
        redis = await get_redis()
        session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        await redis.hset(session_key, mapping={
            "job_id": job_id,
            "updated_at": str(time.time())
        })
        
        logger.info(f"📝 Session {project_uid} updated with job_id: {job_id}")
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
        stream_key = f"events:generation_{project_uid}"
        stop_key = f"stop:{project_uid}"
        
        await redis.delete(session_key, stream_key, stop_key)
        
        logger.info(f"🗑️ Session deleted: {project_uid}")
        return True

    # ============================================================================
    # CHECKPOINT METHODS - For tracking generation progress
    # ============================================================================
    
    @staticmethod
    async def update_checkpoint(
        project_uid: str,
        checkpoint_name: str,
        status: CheckpointStatus,
        message: Optional[str] = None,
        db_ref: Optional[Dict[str, Any]] = None,
        job_type: str = "context"  # "context" or "generation"
    ) -> bool:
        """
        Update a checkpoint in Redis session.
        
        Args:
            project_uid: Project UID (session identifier)
            checkpoint_name: Name of checkpoint (e.g., "web_search", "scraping")
            status: CheckpointStatus enum (PENDING, PROCESSING, COMPLETED, FAILED)
            message: Optional message (error or info)
            db_ref: Optional dict with DB reference (e.g., {"table": "context_history", "id": 123})
            job_type: "context" or "generation" to organize checkpoints
            
        Returns:
            True if updated successfully
            
        Example:
            await SessionService.update_checkpoint(
                project_uid="abc123",
                checkpoint_name="web_search",
                status=CheckpointStatus.COMPLETED,
                db_ref={"table": "context_history", "id": 123}
            )
        """
        redis = await get_redis()
        # Use correct session key based on job type
        if job_type == "context":
            session_key = f"{SessionService.SESSION_PREFIX}:context_{project_uid}"
        else:
            session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        # Get existing checkpoints or create new structure
        checkpoints_json = await redis.hget(session_key, "checkpoints")
        if checkpoints_json:
            checkpoints = json.loads(checkpoints_json)
        else:
            checkpoints = {
                "context_generation": {},
                "website_generation": {},
                "orchestrator": {}  # Added for orchestrator agents
            }
        
        # Determine which section to update
        if job_type == "context":
            section = "context_generation"
        elif job_type == "orchestrator":
            section = "orchestrator"
        else:
            section = "website_generation"
        
        # Ensure section exists (backward compatibility)
        if section not in checkpoints:
            checkpoints[section] = {}
        
        # Create checkpoint data
        checkpoint_data = {
            "status": status.value,
            "timestamp": time.time()
        }
        
        if message:
            checkpoint_data["message"] = message
        
        if db_ref:
            checkpoint_data["db_ref"] = db_ref
        
        # Update checkpoint
        checkpoints[section][checkpoint_name] = checkpoint_data
        checkpoints[section]["last_updated"] = time.time()
        
        # Save back to Redis
        await redis.hset(session_key, "checkpoints", json.dumps(checkpoints))
        await redis.hset(session_key, "updated_at", str(time.time()))
        
        # Update current_phase and current_step in session to track progress
        # This ensures status API always returns accurate current checkpoint
        await redis.hset(session_key, "current_phase", section)
        await redis.hset(session_key, "current_step", checkpoint_name)
        
        logger.info(f"✅ Checkpoint updated: {project_uid} -> {checkpoint_name} = {status.value}")
        return True
    
    @staticmethod
    async def get_checkpoint(
        project_uid: str,
        checkpoint_name: str,
        job_type: str = "context"
    ) -> Optional[Dict[str, Any]]:
        """
        Get a specific checkpoint from Redis.
        
        Args:
            project_uid: Project UID (session identifier)
            checkpoint_name: Name of checkpoint to retrieve
            job_type: "context" or "generation"
            
        Returns:
            Checkpoint data dict if found, None otherwise
        """
        redis = await get_redis()
        # Use correct session key based on job type
        if job_type == "context":
            session_key = f"{SessionService.SESSION_PREFIX}:context_{project_uid}"
        else:
            session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        checkpoints_json = await redis.hget(session_key, "checkpoints")
        if not checkpoints_json:
            return None
        
        checkpoints = json.loads(checkpoints_json)
        section = "context_generation" if job_type == "context" else "website_generation"
        
        return checkpoints.get(section, {}).get(checkpoint_name)
    
    @staticmethod
    async def get_all_checkpoints(project_uid: str) -> Dict[str, Any]:
        """
        Get all checkpoints for unified status API.
        Fetches from BOTH context and generation sessions and merges them.
        
        Args:
            project_uid: Project UID (session identifier)
            
        Returns:
            Dict with context_generation and website_generation sections
        """
        redis = await get_redis()
        
        # Fetch from both sessions
        context_key = f"{SessionService.SESSION_PREFIX}:context_{project_uid}"
        generation_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        # Get checkpoints from both sessions
        context_checkpoints_json = await redis.hget(context_key, "checkpoints")
        generation_checkpoints_json = await redis.hget(generation_key, "checkpoints")
        
        # Initialize result
        result = {
            "context_generation": {},
            "website_generation": {}
        }
        
        # Merge context checkpoints
        if context_checkpoints_json:
            context_data = json.loads(context_checkpoints_json)
            if "context_generation" in context_data:
                result["context_generation"] = context_data["context_generation"]
        
        # Merge generation checkpoints
        if generation_checkpoints_json:
            generation_data = json.loads(generation_checkpoints_json)
            if "website_generation" in generation_data:
                result["website_generation"] = generation_data["website_generation"]
        
        return result

    @staticmethod
    async def clear_checkpoints(project_uid: str, job_type: str = "generation") -> bool:
        """
        Clear all checkpoints for a session (used for fresh generation/update requests).
        
        Args:
            project_uid: Project UID (session identifier)
            job_type: "context" or "generation"
            
        Returns:
            True if cleared successfully
        """
        redis = await get_redis()
        
        # Use correct session key based on job type
        if job_type == "context":
            session_key = f"{SessionService.SESSION_PREFIX}:context_{project_uid}"
        else:
            session_key = f"{SessionService.SESSION_PREFIX}:{project_uid}"
        
        # Reset checkpoints to empty structure
        empty_checkpoints = {
            "context_generation": {},
            "website_generation": {}
        }
        
        await redis.hset(session_key, "checkpoints", json.dumps(empty_checkpoints))
        await redis.hset(session_key, "updated_at", str(time.time()))
        
        logger.info(f"🧹 Checkpoints cleared for: {project_uid} ({job_type})")
        return True




