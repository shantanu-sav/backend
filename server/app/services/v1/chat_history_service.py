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
                        
            # Check if record exists
            existing_record = db.query(ChatHistory).filter(
                and_(
                    ChatHistory.project_id == project_id,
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
                    project_id=project_id,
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


    def get_chat_history(db: Session, project_id: int, user_id: int, workspace_id: int):
        """
        Retrieve chat history for a project, user, and workspace.
        
        Args:
            db: Database session
            project_id: Project ID
            user_id: User ID  
            workspace_id: Workspace ID
            
        Returns:
            ChatHistory record or None if not found
        """
        try:
            # Single query with all three filters combined
            record = db.query(ChatHistory).filter(
                and_(
                    ChatHistory.project_id == project_id,
                    ChatHistory.user_id == user_id,
                    ChatHistory.workspace_id == workspace_id
                )
            ).first()
            
            if record:
                logger.info(f"✅ Found chat history: project_id={project_id}, user_id={user_id}, workspace_id={workspace_id}")
                return record
            else:
                logger.warning(f"❌ No chat history found: project_id={project_id}, user_id={user_id}, workspace_id={workspace_id}")
                return None
        
        except Exception as e:
            logger.error(f"❌ Database error getting chat history: {e}")
            return None
