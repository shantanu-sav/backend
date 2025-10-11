"""
ContextHistory service for handling context history operations.
"""

import asyncio
import logging
import threading
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import and_, text
from app.models.context_history import ContextHistory
from app.models.database import get_db
from app.models.project import Project

logger = logging.getLogger(__name__)

class ContextHistoryService:
    
    # Class-level tracking for pending saves
    _pending_saves = set()
    _pending_lock = threading.Lock()
    
    @staticmethod
    def _get_or_create_context_record(db: Session, project_id: str, user_id: int, workspace_id: int) -> ContextHistory:
        """Get existing context record or create new one. Ensures only ONE record per project."""
        # Try to get existing record first
        existing_record = db.query(ContextHistory).filter(
            and_(
                ContextHistory.project_id == project_id,
                ContextHistory.user_id == user_id,
                ContextHistory.workspace_id == workspace_id
            )
        ).first()
        
        if existing_record:
            return existing_record
        
        # Create new record with empty context if none exists
        new_record = ContextHistory(
            project_id=project_id,
            workspace_id=workspace_id,
            user_id=user_id,
            context={}  # Initialize with empty dict for phases
        )
        db.add(new_record)
        db.flush()  # Get the ID without committing
        return new_record
    
    @staticmethod
    def _save_final_to_db_sync(project_id: str, user_id: int, workspace_id: int, final_context_data: dict):
        """Synchronous DB save for final accumulated context data. Updates single record with all data."""
        db = None
        try:
            # Input validation
            if not project_id or not user_id or not workspace_id:
                raise ValueError("project_id, user_id, and workspace_id are required")
            
            if not final_context_data:
                logger.warning(f"Empty context data for project_id: {project_id}, user_id: {user_id}")
                return

            db = next(get_db())
            logger.debug(f"Saving final context history for project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}")
            
            # Get or create the single context record for this project
            context_record = ContextHistoryService._get_or_create_context_record(db, project_id, user_id, workspace_id)
            
            # Initialize context if None
            if context_record.context is None:
                context_record.context = {}
            
            # Merge final context data into the single record
            for key, value in final_context_data.items():
                if key == "context_history" and key in context_record.context:
                    # Special handling for context_history arrays - combine them
                    existing_history = context_record.context.get("context_history", [])
                    new_history = final_context_data.get("context_history", [])
                    context_record.context["context_history"] = existing_history + new_history
                else:
                    # For phases and other data, update/add directly
                    context_record.context[key] = value
            
            # Force SQLAlchemy to detect the JSON change
            flag_modified(context_record, 'context')
            
            db.commit()
            logger.info(f"Successfully saved final context to single record for project_id: {project_id}")
            logger.debug(f"Current keys in record: {list(context_record.context.keys())}")
            
        except Exception as e:
            logger.error(f"Final context DB save error for project_id: {project_id}, user_id: {user_id}: {e}")
            if db:
                try:
                    db.rollback()
                except Exception as rollback_error:
                    logger.error(f"Failed to rollback transaction: {rollback_error}")
            raise
        finally:
            if db:
                try:
                    db.close()
                except Exception as close_error:
                    logger.error(f"Failed to close database connection: {close_error}")
    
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
        """Synchronous DB save for phase-specific context data. Updates single record with all phases."""
        db = None
        try:
            # Input validation
            if not project_id or not user_id or not workspace_id or not phase:
                raise ValueError("project_id, user_id, workspace_id, and phase are required")
            
            if not phase_data:
                logger.warning(f"Empty phase data for project_id: {project_id}, phase: {phase}")
                return

            db = next(get_db())
            logger.debug(f"Saving phase '{phase}' for project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}")
            
            # Get or create the single context record for this project
            context_record = ContextHistoryService._get_or_create_context_record(db, project_id, user_id, workspace_id)
            
            # Update the specific phase in the context JSON
            if context_record.context is None:
                context_record.context = {}
            
            # Add/update the phase data in the same record
            context_record.context[phase] = phase_data
            
            # Force SQLAlchemy to detect the JSON change
            flag_modified(context_record, 'context')
            
            db.commit()
            logger.info(f"Successfully saved phase '{phase}' to single record for project_id: {project_id}")
            logger.debug(f"Current phases in record: {list(context_record.context.keys())}")
            
        except Exception as e:
            logger.error(f"Phase context DB save error for project_id: {project_id}, phase: {phase}: {e}")
            if db:
                try:
                    db.rollback()
                except Exception as rollback_error:
                    logger.error(f"Failed to rollback transaction: {rollback_error}")
            raise
        finally:
            if db:
                try:
                    db.close()
                except Exception as close_error:
                    logger.error(f"Failed to close database connection: {close_error}")
    
    @staticmethod
    def get_project_context_summary(db: Session, project_id: int, user_id: int, workspace_id: int) -> dict:
        """Get a summary of all phases and data in the single context record."""
        try:
            record = db.query(ContextHistory).filter(
                and_(
                    ContextHistory.project_id == project_id,
                    ContextHistory.user_id == user_id,
                    ContextHistory.workspace_id == workspace_id
                )
            ).first()
            
            if record and record.context:
                phases = [key for key in record.context.keys() if key != "context_history"]
                context_history_count = len(record.context.get("context_history", []))
                
                return {
                    "project_id": project_id,
                    "phases": phases,
                    "context_history_entries": context_history_count,
                    "total_keys": len(record.context.keys()),
                    "record_id": record.id,
                    "created_at": record.created_at.isoformat() if record.created_at else None,
                    "updated_at": record.updated_at.isoformat() if record.updated_at else None
                }
            
            return {"project_id": project_id, "phases": [], "context_history_entries": 0, "total_keys": 0}
            
        except Exception as e:
            logger.error(f"Error getting project context summary: {e}")
            return {"project_id": project_id, "error": str(e)}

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
    def get_specific_phases_direct(db: Session, project_uid: str, user_id: int, phases: list) -> dict:
        """Direct JSON query for specific phases - most efficient approach"""
        try:
            # First get project_id from project_uid
            
            project = db.query(Project).filter(Project.project_uid == project_uid).first()
            if not project:
                logger.warning(f"Project not found for project_uid: {project_uid}")
                return {}
            
            project_id = project.id
            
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

    @staticmethod
    async def restore_context_from_snapshot(project_uid: str, project_id: int, user_id: int, workspace_id: int, snapshot_context: dict):
        """Fast, minimal context restoration from snapshot"""
        try:
            # Quick validation and restore
            phases = ['business', 'qa', 'web', 'chat', 'files']
            if not any(p in snapshot_context for p in phases):
                return False
            
            # Direct DB restore
            await asyncio.get_event_loop().run_in_executor(
                None, ContextHistoryService._restore_snapshot_sync, 
                project_id, user_id, workspace_id, snapshot_context
            )
            return True
        except Exception as e:
            logger.error(f"Context restore failed {project_uid}: {e}")
            return False
    
    @staticmethod
    def _restore_snapshot_sync(project_id: int, user_id: int, workspace_id: int, snapshot_context: dict):
        """Minimal DB restore operation"""
        db = next(get_db())
        try:
            # Get record and update phases
            record = ContextHistoryService._get_or_create_context_record(db, project_id, user_id, workspace_id)
            if record.context is None:
                record.context = {}
            
            # Update phases from snapshot
            for phase in ['business', 'qa', 'web', 'chat', 'files']:
                if phase in snapshot_context and snapshot_context[phase]:
                    record.context[phase] = snapshot_context[phase]
            
            # Save changes
            flag_modified(record, 'context')
            db.commit()
        finally:
            db.close()

context_history_service = ContextHistoryService()