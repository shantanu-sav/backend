"""
Resume helper for checkpoint operations - detect failures and enable resume
"""

import logging
from typing import Optional, Dict, Any
from app.services.v1.session_service import SessionService
from app.services.v1.chat_history_service import ChatHistoryService
from app.services.v1.context_history_service import ContextHistoryService
from app.schemas.v1.session import CheckpointStatus
from app.config.checkpoint_settings import CheckpointConfig, get_next_checkpoint, get_previous_checkpoint
import asyncio
from app.models.database import get_db
from app.models.project import Project
from app.models.context_history import ContextHistory
from sqlalchemy import and_

logger = logging.getLogger(__name__)


class CheckpointResume:
    """Helper class for resuming from checkpoints"""
    
    @staticmethod
    async def _can_resume_checkpoint(
        session,
        checkpoints: dict,
        workflow: list,
        job_type: str
    ) -> bool:
        """
        Check if can resume from checkpoint failure.
        
        Detects: COMPLETED → FAILED pattern (checkpoint failed during execution)
        Example: web_search COMPLETED, scraping FAILED
        
        Args:
            session: Session object
            checkpoints: Checkpoint data dict
            workflow: Workflow order list
            job_type: "context" or "generation"
            
        Returns:
            True if checkpoint failure detected
        """
        last_completed = None
        for checkpoint_phase in workflow:
            checkpoint_name = checkpoint_phase.value
            checkpoint_data = checkpoints.get(checkpoint_name, {})
            status = checkpoint_data.get("status")
            
            if status == CheckpointStatus.COMPLETED.value:
                last_completed = checkpoint_name
            elif status == CheckpointStatus.FAILED.value and last_completed:
                # Checkpoint failed after some completed
                logger.info(f"🔄 Checkpoint failure detected: {checkpoint_name} FAILED after {last_completed} COMPLETED")
                return True
        
        return False
    
    @staticmethod
    async def _can_resume_job(
        session,
        checkpoints: dict,
        workflow: list,
        job_type: str
    ) -> bool:
        """
        Check if can resume from server/worker crash.
        
        Detects: COMPLETED → PROCESSING/RETRYING pattern (job interrupted by crash)
        Example: web_search COMPLETED, scraping PROCESSING, but worker died
        
        Safety: Checks if job is still actively running to prevent race conditions.
        
        Args:
            session: Session object
            checkpoints: Checkpoint data dict (already fetched)
            workflow: Workflow order list
            job_type: "context" or "generation"
            
        Returns:
            True if crash recovery needed
        """
        # Check if any checkpoint is actively PROCESSING/RETRYING with recent timestamp
        import time
        current_time = time.time()
        
        for checkpoint_phase in workflow:
            checkpoint_name = checkpoint_phase.value
            checkpoint_data = checkpoints.get(checkpoint_name, {})
            status = checkpoint_data.get("status")
            timestamp = checkpoint_data.get("timestamp", 0)
            
            # If checkpoint is PROCESSING/RETRYING and updated within last 60 seconds, job is active
            if status in [CheckpointStatus.PROCESSING.value, CheckpointStatus.RETRYING.value]:
                time_since_update = current_time - timestamp
                if time_since_update < 60:  # 60 seconds threshold
                    logger.info(f"⚠️ Job still active: {checkpoint_name} {status} (updated {time_since_update:.1f}s ago)")
                    return False  # Job is still running, not a crash
        
        # Now check for stale PROCESSING/RETRYING after COMPLETED (crash scenario)
        last_completed = None
        for checkpoint_phase in workflow:
            checkpoint_name = checkpoint_phase.value
            checkpoint_data = checkpoints.get(checkpoint_name, {})
            status = checkpoint_data.get("status")
            timestamp = checkpoint_data.get("timestamp", 0)
            
            if status == CheckpointStatus.COMPLETED.value:
                last_completed = checkpoint_name
            elif status in [CheckpointStatus.PROCESSING.value, CheckpointStatus.RETRYING.value] and last_completed:
                # Found stale PROCESSING/RETRYING after completed checkpoints
                time_since_update = current_time - timestamp
                logger.info(f"💥 Crash detected: {checkpoint_name} {status} (stale for {time_since_update:.1f}s) after {last_completed} COMPLETED")
                return True
        
        return False
    
    @staticmethod
    async def can_resume(project_uid: str, job_type: str = "context") -> bool:
        """
        Check if a project can be resumed from checkpoints.
        
        Combines two resume scenarios:
        1. Checkpoint failure: COMPLETED → FAILED (retry exhausted)
        2. Crash recovery: COMPLETED → PROCESSING/RETRYING (worker died, stale checkpoint)
        
        Args:
            project_uid: Project identifier
            job_type: "context" or "generation"
            
        Returns:
            True if can resume from either checkpoint failure or crash
        """
        try:
            session = await SessionService.get_session(project_uid)
            if not session:
                return False
            
            # Fetch checkpoints separately
            all_checkpoints = await SessionService.get_all_checkpoints(project_uid)
            if not all_checkpoints:
                return False
            
            section = "context_generation" if job_type == "context" else "website_generation"
            checkpoints = all_checkpoints.get(section, {})
            
            # Get workflow order
            from app.config.checkpoint_settings import CONTEXT_WORKFLOW_ORDER, GENERATION_WORKFLOW_ORDER
            workflow = CONTEXT_WORKFLOW_ORDER if job_type == "context" else GENERATION_WORKFLOW_ORDER
            
            # Check checkpoint failure (COMPLETED → FAILED)
            if await CheckpointResume._can_resume_checkpoint(session, checkpoints, workflow, job_type):
                return True
            
            # Check crash recovery (COMPLETED → stale PROCESSING/RETRYING)
            if await CheckpointResume._can_resume_job(session, checkpoints, workflow, job_type):
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"Error checking resume capability: {e}")
            return False
    
    @staticmethod
    async def get_last_completed_checkpoint(project_uid: str, job_type: str = "context") -> Optional[str]:
        """
        Get the name of the last completed checkpoint.
        
        Args:
            project_uid: Project identifier
            job_type: "context" or "generation"
            
        Returns:
            Checkpoint name or None
        """
        try:
            session = await SessionService.get_session(project_uid)
            if not session:
                return None
            
            # Fetch checkpoints separately
            all_checkpoints = await SessionService.get_all_checkpoints(project_uid)
            if not all_checkpoints:
                return None
            
            section = "context_generation" if job_type == "context" else "website_generation"
            checkpoints = all_checkpoints.get(section, {})
            
            # Find last completed checkpoint in workflow order
            from app.config.checkpoint_settings import CONTEXT_WORKFLOW_ORDER, GENERATION_WORKFLOW_ORDER
            workflow = CONTEXT_WORKFLOW_ORDER if job_type == "context" else GENERATION_WORKFLOW_ORDER
            
            last_completed = None
            for checkpoint_phase in workflow:
                checkpoint_name = checkpoint_phase.value
                checkpoint_data = checkpoints.get(checkpoint_name, {})
                if checkpoint_data.get("status") == CheckpointStatus.COMPLETED.value:
                    last_completed = checkpoint_name
                else:
                    break  # Stop at first non-completed checkpoint
            
            return last_completed
            
        except Exception as e:
            logger.error(f"Error getting last completed checkpoint: {e}")
            return None
    
    @staticmethod
    async def get_resume_point(project_uid: str, job_type: str = "context") -> Optional[str]:
        """
        Get the checkpoint to resume from (next after last completed).
        
        Args:
            project_uid: Project identifier
            job_type: "context" or "generation"
            
        Returns:
            Checkpoint name to resume from, or None if complete/nothing to resume
        """
        last_completed = await CheckpointResume.get_last_completed_checkpoint(project_uid, job_type)
        
        if not last_completed:
            return None
        
        # Get next checkpoint in workflow
        next_checkpoint = get_next_checkpoint(last_completed, job_type)
        return next_checkpoint
    
    @staticmethod
    async def load_checkpoint_data(
        project_id: int,
        checkpoint_name: str,
        user_id: int,
        workspace_id: int,
        job_type: str = "context"
    ) -> Optional[Dict[str, Any]]:
        """
        Load data from a completed checkpoint for resume operations.
        
        RESUME STRATEGY:
        - web_search: Load from context_history (phase: "business") if available
        - scraping: Re-execute (not saved to database)
        - ai_questions: Load from chat_history (phase: "QA") if available
        - generation: Re-execute (not saved to database)
        
        Args:
            project_id: Database project ID
            checkpoint_name: Checkpoint to load data from
            user_id: User ID
            workspace_id: Workspace ID
            job_type: "context" or "generation"
            
        Returns:
            Checkpoint data dict or None (None = will re-execute checkpoint)
        """
        try:
            # Check if checkpoint is resumable
            if not CheckpointConfig.is_resumable(checkpoint_name):
                logger.warning(f"⚠️ Checkpoint '{checkpoint_name}' is not resumable")
                return None
            
            # Load data based on checkpoint type
            if job_type == "context":
                return await CheckpointResume._load_context_checkpoint_data(
                    project_id, checkpoint_name, user_id, workspace_id
                )
            else:
                return await CheckpointResume._load_generation_checkpoint_data(
                    project_id, checkpoint_name, user_id, workspace_id
                )
                
        except Exception as e:
            logger.error(f"Error loading checkpoint data for '{checkpoint_name}': {e}")
            return None
    
    @staticmethod
    async def _load_context_checkpoint_data(
        project_id: int,
        checkpoint_name: str,
        user_id: int,
        workspace_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Load data for context generation checkpoints.
        
        Data is saved in context_history table by memory_service:
        - web_search → saved in phase "business" (MemoryPhase.BUSINESS)
        - ai_questions → saved in chat_history phase "QA"
        """
        
        if checkpoint_name == "web_search":
            # Web search results are saved in context_history with phase "business"
            # Format: {"user_message": "...", "ai_response": "...", "timestamp": "..."}
            try:
                # Get project_uid from project_id
                def get_web_search_data():
                    db = next(get_db())
                    try:
                        # Get project to get project_uid
                        project = db.query(Project).filter(Project.id == project_id).first()
                        if not project:
                            return None
                        
                        # Get context_history record
                        record = db.query(ContextHistory).filter(
                            and_(
                                ContextHistory.project_id == project_id,
                                ContextHistory.user_id == user_id,
                                ContextHistory.workspace_id == workspace_id
                            )
                        ).first()
                        
                        if record and record.context:
                            # Get business phase data (where web_search is saved)
                            business_data = record.context.get("business", {})
                            if business_data:
                                # Get the latest message
                                messages = business_data.get("messages", [])
                                if messages:
                                    latest = messages[-1]  # Get most recent
                                    return {
                                        "web_search_result": latest.get("ai_response", ""),
                                        "user_prompt": latest.get("user_message", ""),
                                        "timestamp": latest.get("timestamp", "")
                                    }
                        return None
                    finally:
                        db.close()
                
                data = await asyncio.get_event_loop().run_in_executor(None, get_web_search_data)
                if data:
                    logger.info(f"✅ Loaded web_search from context_history (phase: business)")
                    return data
                else:
                    logger.info(f"ℹ️ No web_search data found - will re-execute checkpoint")
            except Exception as e:
                logger.error(f"Error loading web_search data: {e}")
                
        elif checkpoint_name == "ai_questions":
            # Questions are saved in chat_history with phase "QA"
            data = await ChatHistoryService.get_phase_data(project_id, "QA")
            if data:
                logger.info(f"✅ Loaded ai_questions from chat_history (phase: QA)")
                return {"questions": data}
            else:
                logger.info(f"ℹ️ No ai_questions data found - will re-execute checkpoint")
        
        # Note: scraping data is NOT saved to database
        # For resume, we simply re-execute the scraping checkpoint
        
        return None
    
    @staticmethod
    async def _load_generation_checkpoint_data(
        project_id: int,
        checkpoint_name: str,
        user_id: int,
        workspace_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Load data for website generation checkpoints.
        
        Simple approach: Only return metadata, not actual data.
        For resume, we re-execute checkpoints rather than loading old data.
        """
        
        # Note: For generation checkpoints, we don't load data from database
        # We simply re-execute the checkpoint on resume
        # This keeps it simple and ensures fresh execution
        
        logger.info(f"ℹ️ Generation checkpoint '{checkpoint_name}' - will re-execute on resume")
        return None


# Convenience function for easy imports
async def resume_from_checkpoint(
    project_uid: str,
    project_id: int,
    user_id: int,
    workspace_id: int,
    job_type: str = "context"
) -> Dict[str, Any]:
    """
    Resume a project from the last completed checkpoint.
    
    Args:
        project_uid: Project UID
        project_id: Database project ID
        user_id: User ID
        workspace_id: Workspace ID
        job_type: "context" or "generation"
        
    Returns:
        Dict with resume info: {
            "should_resume": bool,  # Worker uses this
            "can_resume": bool,  # Router uses this
            "last_completed": str,
            "resume_from": str,
            "resume_from_checkpoint": str,  # Worker uses this
            "skip_checkpoints": list,  # Worker uses this
            "checkpoint_data": dict
        }
    """
    result = {
        "should_resume": False,
        "can_resume": False,
        "last_completed": None,
        "resume_from": None,
        "resume_from_checkpoint": None,
        "skip_checkpoints": [],
        "checkpoint_data": {}
    }
    
    # Check if can resume
    can_resume = await CheckpointResume.can_resume(project_uid, job_type)
    result["can_resume"] = can_resume
    result["should_resume"] = can_resume  # Same value for worker compatibility
    
    if not can_resume:
        return result
    
    # Get last completed and resume point
    last_completed = await CheckpointResume.get_last_completed_checkpoint(project_uid, job_type)
    resume_from = await CheckpointResume.get_resume_point(project_uid, job_type)
    
    result["last_completed"] = last_completed
    result["resume_from"] = resume_from
    result["resume_from_checkpoint"] = resume_from  # Worker uses this field
    
    # Build skip_checkpoints list (all completed checkpoints before resume_from)
    if last_completed:
        from app.config.checkpoint_settings import CONTEXT_WORKFLOW_ORDER, GENERATION_WORKFLOW_ORDER
        workflow = CONTEXT_WORKFLOW_ORDER if job_type == "context" else GENERATION_WORKFLOW_ORDER
        
        # Fetch checkpoints once for efficiency
        session = await SessionService.get_session(project_uid)
        all_checkpoints = await SessionService.get_all_checkpoints(project_uid) if session else {}
        section = "context_generation" if job_type == "context" else "website_generation"
        checkpoints = all_checkpoints.get(section, {}) if all_checkpoints else {}
        
        skip_list = []
        for checkpoint_phase in workflow:
            checkpoint_name = checkpoint_phase.value
            
            # Add to skip list if completed
            if checkpoint_name == last_completed:
                skip_list.append(checkpoint_phase)  # Add the enum value
                break  # Stop at last completed
            else:
                # Check if this checkpoint is completed
                checkpoint_data = checkpoints.get(checkpoint_name, {})
                if checkpoint_data.get("status") == CheckpointStatus.COMPLETED.value:
                    skip_list.append(checkpoint_phase)  # Add the enum value
        
        result["skip_checkpoints"] = skip_list
        
        # Load data from all completed checkpoints
        for checkpoint_phase in workflow:
            checkpoint_name = checkpoint_phase.value
            
            # Load data for this checkpoint
            data = await CheckpointResume.load_checkpoint_data(
                project_id, checkpoint_name, user_id, workspace_id, job_type
            )
            
            if data:
                result["checkpoint_data"][checkpoint_name] = data
            
            # Stop when we reach last_completed
            if checkpoint_name == last_completed:
                break
    
    logger.info(f"📍 Resume info for {project_uid}: {result}")
    return result


# Convenience function for checking if resume is possible
async def can_resume(project_uid: str, job_type: str = "generation") -> Dict[str, Any]:
    """
    Check if a project can be resumed from checkpoints.
    Returns detailed resume information.
    
    Args:
        project_uid: Project identifier
        job_type: "context" or "generation"
        
    Returns:
        Dict with resume info: {
            "can_resume": bool,
            "resume_from_checkpoint": str,
            "reason": str
        }
    """
    result = {
        "can_resume": False,
        "resume_from_checkpoint": None,
        "reason": "No resume needed"
    }
    
    # Check if can resume using CheckpointResume class
    can_resume_flag = await CheckpointResume.can_resume(project_uid, job_type)
    
    if not can_resume_flag:
        return result
    
    # Get resume point
    resume_from = await CheckpointResume.get_resume_point(project_uid, job_type)
    
    result["can_resume"] = True
    result["resume_from_checkpoint"] = resume_from
    result["reason"] = f"Can resume from checkpoint: {resume_from}"
    
    return result
