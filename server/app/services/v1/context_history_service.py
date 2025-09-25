"""
ContextHistory service for handling context history operations.
"""

import asyncio
import logging
import threading
from sqlalchemy.orm import Session
from sqlalchemy import and_, text
from app.models.context_history import ContextHistory
from app.models.database import get_db

logger = logging.getLogger(__name__)

class ContextHistoryService:
    
    # Class-level tracking for pending saves
    _pending_saves = set()
    _pending_lock = threading.Lock()
    
    
    
    @staticmethod
    def _save_final_to_db_sync(project_id: str, user_id: int, workspace_id: int, final_context_data: dict):
        """Synchronous DB save for final accumulated context data."""
        try:
            db = next(get_db())

            logger.debug(f"Saving final context history for project_id: {project_id}, user_id: {user_id} with data: {final_context_data}")
                        
            # Check if record exists
            existing_record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project_id,
                    ContextHistory.user_id == user_id
                )
            ).first()
            
            if existing_record:
                # Merge with existing context data
                existing_context = existing_record.context or {}
                
                # If both have context_history arrays, combine them
                if "context_history" in existing_context and "context_history" in final_context_data:
                    existing_context_history = existing_context.get("context_history", [])
                    new_context_history = final_context_data.get("context_history", [])
                    combined_context_history = existing_context_history + new_context_history
                    existing_context["context_history"] = combined_context_history
                
                # Merge other context fields
                for key, value in final_context_data.items():
                    if key != "context_history":
                        existing_context[key] = value
                
                existing_record.context = existing_context
            else:
                # Create new record
                context_history = ContextHistory(
                    project_id=project_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    context=final_context_data
                )
                db.add(context_history)
            
            db.commit()
            db.close()
            
        except Exception as e:
            logger.error(f"Final context DB save error: {e}")
            raise
    
    @staticmethod
    async def save_context_phase(project_uid: str, project_id: int, user_id: int, workspace_id: int, phase: str, phase_data: dict):
        """
        Save context data for a specific phase (business, qa, web, etc.).
        """
        try:
            phase_key = f"{project_uid}_{phase}"
            
            # Thread-safe check for pending saves
            with ContextHistoryService._pending_lock:
                if phase_key in ContextHistoryService._pending_saves:
                    return
                ContextHistoryService._pending_saves.add(phase_key)
            
            # Async DB operation
            await asyncio.get_event_loop().run_in_executor(
                None, 
                ContextHistoryService._save_phase_to_db_sync, 
                project_id, 
                user_id,
                workspace_id,
                phase,
                phase_data
            )
            
            logger.info(f"Saved context phase '{phase}' for project: {project_id}")
            
        except Exception as e:
            logger.error(f"Failed to save context phase '{phase}': {e}")
        finally:
            # Always remove from pending saves
            with ContextHistoryService._pending_lock:
                ContextHistoryService._pending_saves.discard(phase_key)
    
    @staticmethod
    def _save_phase_to_db_sync(project_id: str, user_id: int, workspace_id: int, phase: str, phase_data: dict):
        """Synchronous DB save for phase-specific context data."""
        try:
            db = next(get_db())
            
            # Check if record exists
            existing_record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project_id,
                    ContextHistory.user_id == user_id
                )
            ).first()
            
            if existing_record:
                # Update existing record with phase data
                existing_context = existing_record.context or {}
                existing_context[phase] = phase_data
                existing_record.context = existing_context
            else:
                # Create new record with phase data
                context_data = {phase: phase_data}
                context_history = ContextHistory(
                    project_id=project_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    context=context_data
                )
                db.add(context_history)
            
            db.commit()
            db.close()
            
        except Exception as e:
            logger.error(f"Phase context DB save error: {e}")
            raise
    
    @staticmethod
    def get_context_history(db: Session, project_id: int, user_id: int) -> dict:
        """Retrieve context history for a project and user."""
        try:
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project_id,
                    ContextHistory.user_id == user_id
                )
            ).first()
            
            return record.context if record else {}
            
        except Exception as e:
            logger.error(f"Error retrieving context history: {e}")
            return {}
    
    @staticmethod
    def get_context_phase(db: Session, project_id: int, user_id: int, phase: str) -> dict:
        """Retrieve specific phase context for a project and user."""
        try:
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project_id,
                    ContextHistory.user_id == user_id
                )
            ).first()
            
            if record and record.context:
                return record.context.get(phase, {})
            return {}
            
        except Exception as e:
            logger.error(f"Error retrieving context phase '{phase}': {e}")
            return {}
    
    @staticmethod
    def get_specific_phases_direct(db: Session, project_id: int, user_id: int, phases: list) -> dict:
        """Direct JSON query for specific phases - most efficient approach"""
        try:
            # Build dynamic JSON extraction for multiple phases
            json_extracts = []
            for phase in phases:
                json_extracts.append(f"context->'{phase}' as {phase}_data")
            
            json_fields = ", ".join(json_extracts)
            
            # Raw SQL with ORM session
            query = text(f"""
                SELECT {json_fields}
                FROM context_history 
                WHERE project_id = :project_id AND user_id = :user_id
            """)
            
            result = db.execute(query, {
                'project_id': project_id, 
                'user_id': user_id
            }).first()
            
            if result:
                # Convert result to dict
                phase_data = {}
                for phase in phases:
                    data = getattr(result, f"{phase}_data", None)
                    if data:
                        phase_data[phase] = data
                return phase_data
            
            return {}
            
        except Exception as e:
            logger.error(f"Error with direct JSON query for phases {phases}: {e}")
            return {}

context_history_service = ContextHistoryService()