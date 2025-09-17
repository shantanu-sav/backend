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
    
    @staticmethod
    async def save_accumulated_data_optimized(project_id: str, force: bool = False):
        """
        Optimized async save with deduplication and efficient DB operations.
        
        Args:
            project_id: Project identifier to save
            force: Force save even if already pending
        """
        try:
            # Quick check if save is already pending
            if not force and project_id in ChatHistoryService._pending_saves:
                return
                
            if project_id not in ChatHistoryService._project_data_cache:
                return
            
            # Mark as pending to prevent duplicate saves
            ChatHistoryService._pending_saves.add(project_id)
            
            # Extract data under lock quickly
            with ChatHistoryService._cache_lock:
                cache_data = ChatHistoryService._project_data_cache.get(project_id)
                if not cache_data or not cache_data.get("dirty", False):
                    ChatHistoryService._pending_saves.discard(project_id)
                    return
                
                # Create immutable snapshot for DB operation
                snapshot = {
                    "message_id": cache_data["message_id"],
                    "thought": cache_data["thought"].strip(),
                    "reasoning": cache_data["reasoning"].strip(), 
                    "suggestions": cache_data["suggestions"].strip(),
                    "files": list(cache_data.get("files_set", cache_data["files"])),
                    "user_id": cache_data["user_id"],
                    "timestamp": cache_data["last_updated"]
                }
            
            # Async DB operation outside of lock
            await asyncio.get_event_loop().run_in_executor(
                None, 
                ChatHistoryService._save_to_db_sync, 
                project_id, 
                snapshot
            )
            
            # Clean up cache after successful save
            with ChatHistoryService._cache_lock:
                if project_id in ChatHistoryService._project_data_cache:
                    del ChatHistoryService._project_data_cache[project_id]
            
            ChatHistoryService._pending_saves.discard(project_id)
            logger.debug(f"Saved chat history for project: {project_id}")
            
        except Exception as e:
            ChatHistoryService._pending_saves.discard(project_id)
            logger.error(f"Failed to save chat history: {e}")
    
    @staticmethod
    def _save_to_db_sync(project_id: str, workspace_id: int, snapshot: dict):
        """Synchronous DB save operation for thread executor."""
        try:
            db = next(get_db())
            
            # Single query to check existence
            existing_record = db.query(ChatHistory).filter(
                and_(
                    ChatHistory.project_id == project_id,
                    ChatHistory.user_id == str(snapshot["user_id"])
                )
            ).first()
            
            chat_data = {
                "message_id": snapshot["message_id"],
                "thought": snapshot["thought"],
                "reasoning": snapshot["reasoning"],
                "suggestions": snapshot["suggestions"],
                "files": snapshot["files"],
                "timestamp": snapshot["timestamp"]
            }
            
            if existing_record:
                # Efficient update
                existing_record.chat_history = chat_data
            else:
                # Efficient insert
                chat_history = ChatHistory(
                    project_id=project_id,
                    workspace_id=workspace_id,
                    user_id=str(snapshot["user_id"]),
                    chat_history=chat_data
                )
                db.add(chat_history)
            
            db.commit()
            db.close()
            
        except Exception as e:
            logger.error(f"DB save error: {e}")
            raise
    
    @staticmethod
    async def save_final_accumulated_data(project_id: str, user_id: int, final_chat_data: dict):
        """
        Save final accumulated chat data from parser instance.
        Called only once at the end of streaming.
        """
        try:
            if project_id in ChatHistoryService._pending_saves:
                return
                
            ChatHistoryService._pending_saves.add(project_id)
            
            # Async DB operation
            await asyncio.get_event_loop().run_in_executor(
                None, 
                ChatHistoryService._save_final_to_db_sync, 
                project_id, 
                user_id,
                final_chat_data
            )
            
            ChatHistoryService._pending_saves.discard(project_id)
            logger.info(f"Saved final chat history for project: {project_id}")
            
        except Exception as e:
            ChatHistoryService._pending_saves.discard(project_id)
            logger.error(f"Failed to save final chat history: {e}")
    
    @staticmethod
    def _save_final_to_db_sync(workspace_id: int, project_id: str, user_id: int, final_chat_data: dict):
        """Synchronous DB save for final accumulated data."""
        try:
            db = next(get_db())
            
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
    
    @staticmethod
    def get_cached_data(project_id: str):
        """
        Get current cached data for a project (for debugging/monitoring).
        
        Args:
            project_id: Project identifier
        
        Returns:
            Optional[Dict]: Cached data dictionary or None if not found
        """
        with ChatHistoryService._cache_lock:
            return ChatHistoryService._project_data_cache.get(project_id, {}).copy()
    
    @staticmethod
    def cleanup_old_cache(max_age_seconds: int = 3600):
        """
        Clean up old cache entries to prevent memory leaks.
        
        Args:
            max_age_seconds: Maximum age of cache entries in seconds
        """
        try:
            current_time = time.time()
            with ChatHistoryService._cache_lock:
                expired_projects = [
                    pid for pid, data in ChatHistoryService._project_data_cache.items()
                    if current_time - data.get("last_updated", 0) > max_age_seconds
                ]
                
                for pid in expired_projects:
                    del ChatHistoryService._project_data_cache[pid]
                    logger.debug(f"Cleaned up expired cache for project: {pid}")
                    
        except Exception as e:
            logger.error(f"Cache cleanup error: {e}")
