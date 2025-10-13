"""
ContextHistory service for handling context history operations.
"""

import asyncio
import logging
import threading
import copy
import json
from datetime import datetime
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
    def _get_or_create_context_record(db: Session, project_uid: str, user_id: int, workspace_id: int) -> ContextHistory:
        """Get existing context record by project_uid or create a new one if it doesn't exist."""
        # First, get the project_id from project_uid to ensure consistency
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise ValueError(f"Project not found for project_uid: {project_uid}")
        
        project_id = project.id
        
        # Try to get existing record first
        existing_record = db.query(ContextHistory).filter(
            and_(
                ContextHistory.project_id == project_id,
                ContextHistory.user_id == user_id,
                ContextHistory.workspace_id == workspace_id
            )
        ).first()
        
        if existing_record:
            logger.info(f"🔍 FOUND EXISTING CONTEXT RECORD ID: {existing_record.id} for project_uid: {project_uid} (project_id: {project_id})")
            return existing_record
        
        # Create new record if it doesn't exist
        logger.info(f"Creating new context record for project_uid: {project_uid} (project_id: {project_id}), user_id: {user_id}, workspace_id: {workspace_id}")
        new_record = ContextHistory(
            project_id=project_id,
            user_id=user_id,
            workspace_id=workspace_id,
            context={}
        )
        
        db.add(new_record)
        db.flush()  # Flush to get the ID without committing
        logger.info(f"🔍 CREATED NEW CONTEXT RECORD ID: {new_record.id} for project_uid: {project_uid} (project_id: {project_id})")
        
        return new_record
    
    @staticmethod
    def _merge_phase_data(existing_data: dict, new_data: dict, phase: str) -> dict:
        """Intelligently merge new phase data with existing phase data."""
        try:
            # Create deep copies to avoid modifying original data
            merged = copy.deepcopy(existing_data)
            new_copy = copy.deepcopy(new_data)
            
            logger.info(f"🔄 Merging phase '{phase}' data...")
            
            # Add timestamp for tracking when data was merged
            if 'merge_history' not in merged:
                merged['merge_history'] = []
            
            merge_entry = {
                'timestamp': datetime.now().isoformat(),
                'action': 'merged_new_data',
                'new_keys': list(new_copy.keys())
            }
            merged['merge_history'].append(merge_entry)
            
            # Different merge strategies based on phase type
            if phase in ['business', 'web']:
                # For business/web context: accumulate content, merge structured data
                merged = ContextHistoryService._merge_business_context(merged, new_copy)
                
            elif phase == 'questions':
                # For questions: merge arrays, avoid duplicates
                merged = ContextHistoryService._merge_questions_context(merged, new_copy)
                
            elif phase == 'qa':
                # For Q&A: append to conversation history
                merged = ContextHistoryService._merge_qa_context(merged, new_copy)
                
            else:
                # Generic merge: combine dictionaries, append arrays, override primitives
                merged = ContextHistoryService._merge_generic_context(merged, new_copy)
            
            logger.info(f"✅ Successfully merged phase '{phase}' data")
            return merged
            
        except Exception as e:
            logger.error(f"Error merging phase data for '{phase}': {e}")
            # Fallback: return new data if merge fails
            return new_data
    
    @staticmethod
    def _merge_business_context(existing: dict, new: dict) -> dict:
        """Merge business context data - accumulate text content, merge structured data."""
        # Merge ai_response content
        if 'ai_response' in existing and 'ai_response' in new:
            # Combine AI responses with separator
            existing['ai_response'] += f"\n\n--- Additional Context ---\n{new['ai_response']}"
        elif 'ai_response' in new:
            existing['ai_response'] = new['ai_response']
        
        # Merge other fields
        for key, value in new.items():
            if key not in existing:
                existing[key] = value
            elif key != 'ai_response':  # Already handled above
                if isinstance(value, str):
                    existing[key] = f"{existing[key]}\n{value}"
                elif isinstance(value, (list, dict)):
                    existing[key] = ContextHistoryService._merge_generic_context({key: existing[key]}, {key: value})[key]
                else:
                    existing[key] = value  # Override primitives
        
        return existing
    
    @staticmethod
    def _merge_questions_context(existing: dict, new: dict) -> dict:
        """Merge questions context - avoid duplicates, merge question arrays."""
        # Handle ai_response which contains the questions JSON
        if 'ai_response' in new:
            try:
                new_questions = json.loads(new['ai_response']) if isinstance(new['ai_response'], str) else new['ai_response']
                
                if 'ai_response' in existing:
                    existing_questions = json.loads(existing['ai_response']) if isinstance(existing['ai_response'], str) else existing['ai_response']
                    
                    # Merge follow_up_questions arrays
                    if 'follow_up_questions' in new_questions and 'follow_up_questions' in existing_questions:
                        existing_ids = {q.get('id') for q in existing_questions['follow_up_questions']}
                        new_questions_filtered = [q for q in new_questions['follow_up_questions'] if q.get('id') not in existing_ids]
                        existing_questions['follow_up_questions'].extend(new_questions_filtered)
                        existing['ai_response'] = json.dumps(existing_questions)
                    else:
                        existing['ai_response'] = new['ai_response']
                else:
                    existing['ai_response'] = new['ai_response']
            except Exception as e:
                logger.error(f"Error merging questions JSON: {e}")
                existing['ai_response'] = new.get('ai_response', existing.get('ai_response', ''))
        
        # Merge other fields
        for key, value in new.items():
            if key not in existing and key != 'ai_response':
                existing[key] = value
        
        return existing
    
    @staticmethod
    def _merge_qa_context(existing: dict, new: dict) -> dict:
        """Merge Q&A context - append to conversation history."""
        # Create conversation history array if it doesn't exist
        if 'conversation_history' not in existing:
            existing['conversation_history'] = []
        
        # Add new Q&A to conversation history
        qa_entry = {
            'timestamp': new.get('timestamp', datetime.now().isoformat()),
            'user_message': new.get('user_message', ''),
            'ai_response': new.get('ai_response', ''),
            'phase': new.get('phase', 'qa')
        }
        existing['conversation_history'].append(qa_entry)
        
        # Update latest response
        for key, value in new.items():
            if key not in existing or key in ['user_message', 'ai_response', 'timestamp']:
                existing[key] = value
        
        return existing
    
    @staticmethod
    def _merge_generic_context(existing: dict, new: dict) -> dict:
        """Generic context merge - combine dicts, append arrays, override primitives."""
        for key, value in new.items():
            if key not in existing:
                existing[key] = value
            elif isinstance(value, dict) and isinstance(existing[key], dict):
                existing[key] = ContextHistoryService._merge_generic_context(existing[key], value)
            elif isinstance(value, list) and isinstance(existing[key], list):
                existing[key].extend(value)
            else:
                existing[key] = value  # Override primitives
        
        return existing
    
    @staticmethod
    def _save_final_to_db_sync(project_uid: str, user_id: int, workspace_id: int, final_context_data: dict):
        """Synchronous DB save for final accumulated context data. Updates single record with all data."""
        db = None
        try:
            # Input validation
            if not project_uid or not user_id or not workspace_id:
                logger.error(f"Missing required parameters - project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
                raise ValueError("project_uid, user_id, and workspace_id are required")
            
            if not final_context_data:
                logger.warning(f"Empty context data for project_uid: {project_uid}, user_id: {user_id}")
                return

            db = next(get_db())
            logger.debug(f"Saving final context history for project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
            
            # Get or create the single context record for this project
            context_record = ContextHistoryService._get_or_create_context_record(db, project_uid, user_id, workspace_id)
            
            # Additional safety check
            if context_record is None:
                logger.error(f"Failed to get or create context record for project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
                raise ValueError("Failed to get or create context record")
            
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
            logger.info(f"Successfully saved final context to single record for project_uid: {project_uid}")
            logger.debug(f"Current keys in record: {list(context_record.context.keys())}")
            
        except Exception as e:
            logger.error(f"Final context DB save error for project_uid: {project_uid}, user_id: {user_id}: {e}")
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
            
            # Async DB operation using project_uid for consistency
            await asyncio.get_event_loop().run_in_executor(
                None, 
                ContextHistoryService._save_phase_to_db_sync, 
                project_uid,
                user_id,
                workspace_id,
                phase,
                phase_data
            )
            
            logger.info(f"Saved context phase '{phase}' for project_uid: {project_uid}")
            
        except Exception as e:
            logger.error(f"Failed to save context phase '{phase}': {e}")
        finally:
            # Always remove from pending saves
            with ContextHistoryService._pending_lock:
                ContextHistoryService._pending_saves.discard(phase_key)
    
    @staticmethod
    def _save_phase_to_db_sync(project_uid: str, user_id: int, workspace_id: int, phase: str, phase_data: dict):
        """Synchronous DB save for phase-specific context data using project_uid for consistency."""
        db = None
        try:
            # Input validation
            if not project_uid or not user_id or not workspace_id or not phase:
                logger.error(f"Missing required parameters - project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}, phase: {phase}")
                raise ValueError("project_uid, user_id, workspace_id, and phase are required")
            
            if not phase_data:
                logger.warning(f"Empty phase data for project_uid: {project_uid}, phase: {phase}")
                return

            db = next(get_db())
            logger.info(f"🔍 CONTEXT SAVE DEBUG - Saving phase '{phase}' for project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
            
            # Get or create the single context record for this project using project_uid
            context_record = ContextHistoryService._get_or_create_context_record(db, project_uid, user_id, workspace_id)
            
            # Additional safety check
            if context_record is None:
                logger.error(f"Failed to get or create context record for project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
                raise ValueError("Failed to get or create context record")
            
            logger.info(f"🔍 USING CONTEXT RECORD ID: {context_record.id}, CURRENT PHASES: {list(context_record.context.keys()) if context_record.context else []}")
            
            # Update the specific phase in the context JSON
            if context_record.context is None:
                context_record.context = {}
            
            # Merge/accumulate phase data instead of replacing
            if phase in context_record.context:
                # Phase already exists - merge the data
                existing_phase_data = context_record.context[phase]
                logger.info(f"🔄 MERGING new data with existing phase '{phase}' data")
                
                # Intelligent merging based on data structure
                merged_data = ContextHistoryService._merge_phase_data(existing_phase_data, phase_data, phase)
                context_record.context[phase] = merged_data
            else:
                # First time for this phase - just add it
                logger.info(f"➕ ADDING new phase '{phase}' data")
                context_record.context[phase] = phase_data
            
            logger.info(f"🔍 AFTER PROCESSING PHASE '{phase}', RECORD {context_record.id} NOW HAS PHASES: {list(context_record.context.keys())}")
            
            # Force SQLAlchemy to detect the JSON change
            flag_modified(context_record, 'context')
            
            db.commit()
            logger.info(f"Successfully saved phase '{phase}' to single record for project_uid: {project_uid} (record_id: {context_record.id})")
            logger.debug(f"Current phases in record: {list(context_record.context.keys())}")
            
        except Exception as e:
            logger.error(f"Phase context DB save error for project_uid: {project_uid}, phase: {phase}: {e}")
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
                project_uid, user_id, workspace_id, snapshot_context
            )
            return True
        except Exception as e:
            logger.error(f"Context restore failed {project_uid}: {e}")
            return False
    
    @staticmethod
    def _restore_snapshot_sync(project_uid: str, user_id: int, workspace_id: int, snapshot_context: dict):
        """Minimal DB restore operation"""
        db = next(get_db())
        try:
            # Get record and update phases
            record = ContextHistoryService._get_or_create_context_record(db, project_uid, user_id, workspace_id)
            
            # Additional safety check
            if record is None:
                logger.error(f"Failed to get or create context record for project_uid: {project_uid}, user_id: {user_id}, workspace_id: {workspace_id}")
                raise ValueError("Failed to get or create context record")
            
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