"""
ChatHistory service for handling chat history operations.
"""

import asyncio
import logging
import threading
from sqlalchemy.orm import Session
from sqlalchemy import and_
from app.models.chat_history import ChatHistory
from app.models.database import get_db
import time
from app.models.project import Project

logger = logging.getLogger(__name__)

class ChatHistoryService:
    
    # Class-level tracking for pending saves
    _pending_saves = set()
    _pending_lock = threading.Lock()
    
    def add_chat_history(self, db: Session, project_id: int, workspace_id: int, user_id: int, chat_data: dict):
        """Create a new chat history record."""
        chat_history = ChatHistory(
            project_id=project_id,
            workspace_id=workspace_id,
            user_id=user_id,
            chat_history=chat_data
        )
        
        db.add(chat_history)
        db.commit()
        db.refresh(chat_history)
        
        return chat_history
    
    @staticmethod
    async def save_final_accumulated_data(project_id: str, user_id: int, workspace_id: int, final_chat_data: dict):
        """
        Save final accumulated chat data from parser instance.
        Called only once at the end of streaming.
        """
        try:
            # Thread-safe check for pending saves
            with ChatHistoryService._pending_lock:
                if project_id in ChatHistoryService._pending_saves:
                    return
                ChatHistoryService._pending_saves.add(project_id)
            
            # Async DB operation
            await asyncio.get_event_loop().run_in_executor(
                None, 
                ChatHistoryService._save_final_to_db_sync, 
                project_id, 
                user_id,
                workspace_id,
                final_chat_data
            )
            
            logger.info(f"Saved final chat history for project: {project_id}")
            
        except Exception as e:
            logger.error(f"Failed to save final chat history: {e}")
        finally:
            # Always remove from pending saves
            with ChatHistoryService._pending_lock:
                ChatHistoryService._pending_saves.discard(project_id)
    
    @staticmethod
    def _save_final_to_db_sync(project_id: str, user_id: int, workspace_id: int, final_chat_data: dict):
        """Synchronous DB save for final accumulated data."""
        try:
            db = next(get_db())

            logger.debug(f"Saving final chat history for project_id: {project_id}, user_id: {user_id} with data: {final_chat_data}")
            
            # Get actual project ID from project table using UUID
            project_record = db.query(Project).filter(
                Project.project_uid == project_id,
                Project.creator_id == user_id
            ).first()
            
            if not project_record:
                logger.warning(f"Project not found for UUID: {project_id}, user: {user_id}")
                db.close()
                return
                
            actual_project_id = project_record.id
            
            # Check if record exists
            existing_record = db.query(ChatHistory).filter(
                and_(
                    ChatHistory.project_id == actual_project_id,
                    ChatHistory.user_id == user_id
                )
            ).first()
            
            if existing_record:
                # Append to existing chat_history array instead of replacing
                existing_chat_history = existing_record.chat_history.get("chat_history", [])
                new_chat_history = final_chat_data.get("chat_history", [])
                
                # Combine existing and new chat history
                combined_chat_history = existing_chat_history + new_chat_history
                
                # Update with combined data
                existing_record.chat_history = {"chat_history": combined_chat_history}
            else:
                # Create new record
                chat_history = ChatHistory(
                    project_id=actual_project_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    chat_history=final_chat_data
                )
                db.add(chat_history)
            
            db.commit()
            db.close()
            
        except Exception as e:
            logger.error(f"Final DB save error: {e}")
            raise
