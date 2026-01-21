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
    def save_context_phase(project_uid: str, project_id: int, user_id: int, workspace_id: int, phase: str, phase_data: dict):
        """Save context data as Redis-compatible strings - same format as Redis"""
        try:
            phase_key = f"{project_uid}_{phase}"
            
            # Thread-safe check for pending saves
            with ContextHistoryService._pending_lock:
                if phase_key in ContextHistoryService._pending_saves:
                    return
                ContextHistoryService._pending_saves.add(phase_key)
            db = next(get_db())
            
            # Get or create context record using the provided project_id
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
                logger.info(f"✅ SAVE: Created new context record - project_uid={project_uid}, project_id={project_id}, user_id={user_id}, workspace_id={workspace_id}")
            
            # Handle phase data - store as Redis-compatible strings
            if record.context is None:
                record.context = {}
            
            # Convert phase_data to Redis string format
            user_message = phase_data.get("user_message", "")
            ai_response = phase_data.get("ai_response", "")
            
            # Format as Redis string: "User: message\nAssistant: response"
            new_content = ""
            if user_message.strip():
                new_content += f"User: {user_message}"
            if ai_response.strip():
                if new_content:
                    new_content += f"\nAssistant: {ai_response}"
                else:
                    new_content = f"Assistant: {ai_response}"
            
            if phase == "web":
                # Web phase: replace completely (like Redis replace_phase_memory)
                record.context[phase] = new_content
            else:
                # Other phases: append to existing string content
                existing_content = record.context.get(phase, "")
                if existing_content.strip():
                    record.context[phase] = f"{existing_content}\n{new_content}"
                else:
                    record.context[phase] = new_content
            
            # Mark as modified and save
            flag_modified(record, 'context')
            db.commit()
            
            logger.info(f"✅ SAVE: Saved phase '{phase}' - project_uid={project_uid}, project_id={project_id}, user_id={user_id}, workspace_id={workspace_id}")
            
        except Exception as e:
            logger.error(f"Error saving context phase: {e}")
            if db:
                db.rollback()
        finally:
            # Always remove from pending saves
            with ContextHistoryService._pending_lock:
                ContextHistoryService._pending_saves.discard(phase_key)
            if db:
                db.close()
    
    @staticmethod
    def get_context_history(project_uid: str, user_id: int, workspace_id: int) -> dict:
        """Get full context history - returns Redis-compatible string format"""
        try:
            db = next(get_db())
            
            # Get project_id
            project = db.query(Project).filter(Project.project_uid == project_uid).first()
            if not project:
                logger.warning(f"❌ Project not found for project_uid={project_uid}")
                return {}
            
            logger.info(f"🔍 Querying ContextHistory for project_id={project.id}, user_id={user_id}, workspace_id={workspace_id}")
            
            # Get context record
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project.id,
                    ContextHistory.user_id == user_id,
                    ContextHistory.workspace_id == workspace_id
                )
            ).first()
            
            if not record:
                logger.warning(f"❌ No ContextHistory record found for project_id={project.id}, user_id={user_id}, workspace_id={workspace_id}")
                db.close()
                return {}
            
            logger.info(f"✅ Found ContextHistory record with phases: {list(record.context.keys()) if record.context else 'empty'}")
            
            db.close()
            
            # Convert structured data to flat strings for prompt usage
            if not record.context:
                return {}
            
            formatted_context = {}
            for phase, phase_data in record.context.items():
                if isinstance(phase_data, dict) and "messages" in phase_data:
                    # Convert messages array to string format
                    messages_list = phase_data.get("messages", [])
                    formatted_lines = []
                    for msg in messages_list:
                        user_msg = msg.get("user_message", "")
                        ai_msg = msg.get("ai_response", "")
                        if user_msg:
                            formatted_lines.append(f"User: {user_msg}")
                        if ai_msg:
                            formatted_lines.append(f"Assistant: {ai_msg}")
                    formatted_context[phase] = "\n".join(formatted_lines)
                else:
                    # Already in string format or other format
                    formatted_context[phase] = phase_data
            
            logger.info(f"✅ Formatted {len(formatted_context)} phases for prompt: {list(formatted_context.keys())}")
            return formatted_context
            
        except Exception as e:
            logger.error(f"Error getting context history for project_uid={project_uid}: {e}", exc_info=True)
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
            # Get project_id
            project = db.query(Project).filter(Project.project_uid == project_uid).first()
            if not project:
                logger.warning(f"No project found with project_uid: {project_uid}")
                return {}
            
            # Get context record
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project.id,
                    ContextHistory.user_id == user_id,
                    ContextHistory.workspace_id == workspace_id
                )
            ).first()
            
            if not record or not record.context:
                logger.info(f"No context record found for project {project_uid}")
                return {}
            
            # Extract requested phases data
            phases_data = {}
            for phase in phases:
                phase_data = record.context.get(phase)
                if phase_data:
                    phases_data[phase] = phase_data

            logger.info(f"Retrieved {len(phases_data)} phases for project {project_uid}")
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