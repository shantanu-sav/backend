"""
ContextHistory service for handling context history operations.
Simple JSON storage similar to memory_service file persistence.
"""

import asyncio
import logging
import json
import threading
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import and_
from app.models.context_history import ContextHistory
from app.models.database import get_db
from app.models.project import Project

logger = logging.getLogger(__name__)

class ContextHistoryService:
    """Simple context storage service - just like memory_service JSON files"""
    
    # Class-level tracking for pending saves
    _pending_saves = set()
    _pending_lock = threading.Lock()
    
    @staticmethod
    async def save_context_phase(project_uid: str, project_id: int, user_id: int, workspace_id: int, phase: str, phase_data: dict):
        """Save context data for a specific phase with retry logic - simple like memory_service JSON"""
        max_retries = 2  # Always retry once (2 attempts total) for all phases
        last_error = None
        
        for attempt in range(max_retries):
            db = None
            try:
                if attempt > 0:
                    logger.info(f"🔄 Retry attempt {attempt + 1}/{max_retries} for phase '{phase}' in {project_uid}")
                
                logger.info(f"🟢 save_context_phase CALLED - project_uid: {project_uid}, project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}, phase: {phase} (attempt {attempt + 1})")
                logger.info(f"📦 phase_data keys: {list(phase_data.keys()) if phase_data else 'None'}")
                
                # Validate required parameters
                if not project_uid:
                    logger.error(f"❌ save_context_phase: Missing project_uid")
                    return
                if project_id is None:
                    logger.error(f"❌ save_context_phase: Missing project_id for {project_uid}")
                    return
                if user_id is None:
                    logger.error(f"❌ save_context_phase: Missing user_id for {project_uid}")
                    return
                if workspace_id is None:
                    logger.error(f"❌ save_context_phase: Missing workspace_id for {project_uid}")
                    return
                
                phase_key = f"{project_uid}_{phase}"
                
                # Thread-safe check for pending saves
                with ContextHistoryService._pending_lock:
                    if phase_key in ContextHistoryService._pending_saves:
                        logger.debug(f"⏭️ Skipping duplicate save for {phase_key}")
                        return
                    ContextHistoryService._pending_saves.add(phase_key)
                
                db = next(get_db())
                
                logger.info(f"🔍 Looking for context record - project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}, phase: {phase}")
                
                # Get or create context record using the provided project_id
                record = db.query(ContextHistory).filter(
                    and_(
                        ContextHistory.project_id == project_id,
                        ContextHistory.user_id == user_id,
                        ContextHistory.workspace_id == workspace_id
                    )
                ).first()
                
                if not record:
                    logger.info(f"📝 Creating new context record for {project_uid} (project_id: {project_id})")
                    # Create new record with empty context
                    record = ContextHistory(
                        project_id=project_id,
                        user_id=user_id,
                        workspace_id=workspace_id,
                        context={}
                    )
                    db.add(record)
                    db.flush()
                    logger.info(f"✅ Created new context record for {project_uid}")
                else:
                    logger.info(f"✅ Found existing context record for {project_uid}")
                
                # Handle phase data similar to memory service _persist_to_file
                if record.context is None:
                    record.context = {}
                
                # For web phase, replace completely; for other phases, append/add to existing
                if phase == "web":
                    # Web phase: replace completely (like memory service replace_phase_memory)
                    logger.info(f"📝 Replacing WEB phase data (replace mode)")
                    record.context[phase] = phase_data
                else:
                    # Other phases: append to existing data (like memory service _persist_to_file)
                    if phase not in record.context:
                        # First time for this phase - create with messages list
                        logger.info(f"📝 Creating NEW phase entry for '{phase}'")
                        record.context[phase] = {
                            "messages": [],
                            "last_updated": "",
                            "message_count": 0
                        }
                    else:
                        logger.info(f"📝 Appending to EXISTING phase entry for '{phase}' (current count: {record.context[phase].get('message_count', 0)})")
                    
                    # Add single conversation turn (user + AI as one unit)
                    timestamp = phase_data.get("timestamp", datetime.now().isoformat())
                    conversation_turn = {
                        "user_message": phase_data.get("user_message", ""),
                        "ai_response": phase_data.get("ai_response", ""),
                        "timestamp": timestamp,
                        "phase": phase
                    }
                    
                    # Append single conversation turn to existing ones
                    record.context[phase]["messages"].append(conversation_turn)
                    record.context[phase]["last_updated"] = timestamp
                    record.context[phase]["message_count"] = len(record.context[phase]["messages"])
                    
                    logger.info(f"📊 Phase '{phase}' now has {record.context[phase]['message_count']} messages")
                
                # Mark as modified and save
                flag_modified(record, 'context')
                db.commit()
                
                logger.info(f"✅✅✅ Successfully COMMITTED phase '{phase}' to database for project {project_uid} (project_id: {project_id}) on attempt {attempt + 1}")
                logger.info(f"📋 Final context structure for project: {list(record.context.keys())}")
                
                # Success - exit retry loop
                return
                
            except Exception as e:
                last_error = e
                logger.error(f"❌ Error saving context phase '{phase}' for {project_uid} (attempt {attempt + 1}/{max_retries}): {e}", exc_info=True)
                if db:
                    db.rollback()
                
                # If not last attempt, wait before retry
                if attempt < max_retries - 1:
                    await asyncio.sleep(1)  # 1 second delay before retry
                    logger.info(f"🔄 Retrying save for phase '{phase}' after error...")
                    
            finally:
                # Always remove from pending saves
                with ContextHistoryService._pending_lock:
                    ContextHistoryService._pending_saves.discard(phase_key)
                if db:
                    db.close()
        
        # If we exhausted all retries, log final error
        if last_error:
            logger.error(f"❌ CRITICAL: Failed to save phase '{phase}' for {project_uid} after {max_retries} attempts. Last error: {last_error}")
    
    @staticmethod
    def get_context_history(project_uid: str, user_id: int, workspace_id: int) -> dict:
        """Get full context history - simple like memory_service"""
        try:
            logger.info(f"🔵 get_context_history CALLED - project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
            
            db = next(get_db())
            
            # Get project_id
            project = db.query(Project).filter(Project.project_uid == project_uid).first()
            if not project:
                logger.warning(f"⚠️ Project not found for project_uid: {project_uid}")
                return {}
            
            logger.info(f"✅ Found project with id: {project.id}")
            
            # Get context record with user_id and workspace_id filter
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project.id,
                    ContextHistory.user_id == user_id,
                    ContextHistory.workspace_id == workspace_id
                )
            ).first()
            
            # Fallback: If no record found with filters, try project_id only
            if not record:
                logger.info(f"📊 No context found with user_id={user_id}, workspace_id={workspace_id}, trying fallback by project_id only for {project_uid}")
                record = db.query(ContextHistory).filter(
                    ContextHistory.project_id == project.id
                ).first()
                
                if record:
                    logger.info(f"✅ Found context with project_id only (stored with user_id={record.user_id}, workspace_id={record.workspace_id})")
            
            if record and record.context:
                logger.info(f"✅✅ Retrieved context with phases: {list(record.context.keys())}")
                for phase_name, phase_content in record.context.items():
                    if isinstance(phase_content, dict) and 'message_count' in phase_content:
                        logger.info(f"  📋 Phase '{phase_name}': {phase_content.get('message_count', 0)} messages")
                    else:
                        logger.info(f"  📋 Phase '{phase_name}': custom data structure")
            else:
                logger.warning(f"⚠️ No context record found in database for project {project_uid}")
            
            db.close()
            return record.context if record and record.context else {}
            
        except Exception as e:
            logger.error(f"❌ Error getting context history: {e}", exc_info=True)
            return {}
    
    @staticmethod
    def get_context_phase(project_uid: str, user_id: int, workspace_id: int, phase: str) -> dict:
        """Get specific phase - simple like memory_service"""
        try:
            context = ContextHistoryService.get_context_history(project_uid, user_id, workspace_id)
            return context.get(phase, {})
        except Exception as e:
            logger.error(f"Error getting phase '{phase}': {e}")
            return {}

    @staticmethod
    def get_specific_phases_direct(db: Session, project_uid: str, user_id: int, phases: list, workspace_id: int = 1) -> dict:
        """Get specific phases data directly with provided db session - for memory_service integration"""
        try:
            logger.info(f"🔵 get_specific_phases_direct CALLED - project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}, requested_phases: {phases}")
            
            # Get project_id
            project = db.query(Project).filter(Project.project_uid == project_uid).first()
            if not project:
                logger.warning(f"⚠️ No project found with project_uid: {project_uid}")
                return {}
            
            logger.info(f"✅ Found project with id: {project.id}")
            
            # Get context record
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project.id,
                    ContextHistory.user_id == user_id,
                    ContextHistory.workspace_id == workspace_id
                )
            ).first()
            
            if not record or not record.context:
                logger.warning(f"⚠️ No context record found in database for project {project_uid}")
                return {}
            
            logger.info(f"✅ Found context record with phases: {list(record.context.keys())}")
            
            # Extract requested phases data
            phases_data = {}
            for phase in phases:
                phase_data = record.context.get(phase)
                if phase_data:
                    phases_data[phase] = phase_data
                    if isinstance(phase_data, dict) and 'message_count' in phase_data:
                        logger.info(f"  ✅ Extracted phase '{phase}': {phase_data.get('message_count', 0)} messages")
                    else:
                        logger.info(f"  ✅ Extracted phase '{phase}': custom data")
                else:
                    logger.warning(f"  ⚠️ Phase '{phase}' NOT found in context")

            logger.info(f"✅✅ Retrieved {len(phases_data)}/{len(phases)} requested phases for project {project_uid}")
            return phases_data
            
        except Exception as e:
            logger.error(f"Error getting specific phases for project {project_uid}: {e}")
            return {}

    @staticmethod
    async def restore_context_from_snapshot(project_uid: str, project_id: int, user_id: int, workspace_id: int, snapshot_context: dict):
        """Simple context restoration from snapshot - restore as-is"""
        try:
            if not snapshot_context:
                return False
            
            # Direct DB restore
            await asyncio.get_event_loop().run_in_executor(
                None, ContextHistoryService._restore_snapshot_sync, 
                project_uid, project_id, user_id, workspace_id, snapshot_context
            )
            return True
        except Exception as e:
            logger.error(f"Context restore failed {project_uid}: {e}")
            return False
    
    @staticmethod
    def _restore_snapshot_sync(project_uid: str, project_id: int, user_id: int, workspace_id: int, snapshot_context: dict):
        """Minimal DB restore operation"""
        db = next(get_db())
        try:
            # Get or create context record
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project_id,
                    ContextHistory.user_id == user_id,
                    ContextHistory.workspace_id == workspace_id
                )
            ).first()
            
            if not record:
                # Create new record with empty context
                record = ContextHistory(
                    project_id=project_id,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    context={}
                )
                db.add(record)
                db.flush()
                logger.info(f"Created new context record for restore: {project_uid}")
            
            # Simple restore - just set the entire snapshot as context
            record.context = snapshot_context
            
            # Save changes
            flag_modified(record, 'context')
            db.commit()
            logger.info(f"Restored context from snapshot for {project_uid}")
        except Exception as e:
            logger.error(f"Error in restore snapshot sync: {e}")
            db.rollback()
        finally:
            db.close()

# Global service instance
context_history_service = ContextHistoryService()