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

    @staticmethod
    async def save_questions_to_chat_history(
        project_id: int,
        user_id: int,
        workspace_id: int,
        questions: list
    ) -> bool:
        """
        Save AI-generated questions to chat_history table.
        Called from context worker when questions_complete event arrives.
        
        Args:
            project_id: Project ID
            user_id: User ID
            workspace_id: Workspace ID
            questions: List of question strings
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # Run DB operation in thread pool executor (async-safe)
            await asyncio.get_event_loop().run_in_executor(
                None,
                ChatHistoryService._save_questions_sync,
                project_id,
                user_id,
                workspace_id,
                questions
            )
            
            logger.info(f"💾 Saved {len(questions)} questions to chat_history for project {project_id}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to save questions to chat_history: {e}", exc_info=True)
            return False
    
    @staticmethod
    def _save_questions_sync(project_id: int, user_id: int, workspace_id: int, questions: list):
        """Synchronous DB operation to save questions."""
        import time
        
        try:
            db = next(get_db())
            
            # Check if record exists
            existing_record = db.query(ChatHistory).filter(
                and_(
                    ChatHistory.project_id == project_id,
                    ChatHistory.user_id == user_id
                )
            ).first()
            
            # Format questions as chat messages
            # Questions come in format: {"follow_up_questions": [{"id": 1, "topic": "...", "question": "...", "answer_format": "..."}, ...]}
            # Store questions directly in content (already has follow_up_questions key)
            chat_message = {
                "role": "assistant",
                "content": questions,  # Questions already has the correct structure
                "phase": "QA",
                "timestamp": time.time()
            }
            
            if existing_record:
                # Append questions message to existing chat_history
                existing_chat = existing_record.chat_history.get("chat_history", [])
                existing_chat.append(chat_message)
                existing_record.chat_history = {"chat_history": existing_chat}
            else:
                # Create new chat_history record with questions
                new_chat_history = ChatHistory(
                    project_id=project_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    chat_history={"chat_history": [chat_message]}
                )
                db.add(new_chat_history)
            
            db.commit()
            db.close()
            
        except Exception as e:
            logger.error(f"❌ Sync DB save error for questions: {e}")
            raise
    
    # ============================================================================
    # SECRET METADATA TRACKING - Simple method to store secret keys (no values!)
    # ============================================================================
    
    @staticmethod
    def save_secret_metadata(project_id: int, user_id: int, secret_data: dict) -> bool:
        """
        Save secret metadata to last assistant message in chat history.
        Stores ONLY key names, never values. Integrates with existing ai_response structure.
        
        Args:
            project_id: Project ID
            user_id: User ID
            secret_data: Dict with secrets, e.g.:
                {"NOTION_API_KEY": "sk_xxx", "DATABASE_ID": "db_xxx"}
                or {"integration": "Notion", "secrets": {...}}
        
        Returns:
            True if successful, False otherwise
            
        Example:
            ChatHistoryService.save_secret_metadata(
                project_id=123,
                user_id=456,
                secret_data={"STRIPE_KEY": "sk_test_xxx", "integration": "Stripe"}
            )
        """
        try:
            db = next(get_db())
            record = db.query(ChatHistory).filter(
                and_(ChatHistory.project_id == project_id, ChatHistory.user_id == user_id)
            ).first()
            
            if not record:
                db.close()
                return False
            
            chat_history = record.chat_history.get("chat_history", [])
            if not chat_history:
                db.close()
                return False
            
            # Find last assistant message
            for i in range(len(chat_history) - 1, -1, -1):
                if chat_history[i].get("sender") == "assistant":
                    if "ai_response" not in chat_history[i]:
                        chat_history[i]["ai_response"] = {}
                    
                    # Extract only key names (not values!)
                    keys = []
                    integration = secret_data.get("integration")
                    
                    if "secrets" in secret_data:
                        keys = list(secret_data["secrets"].keys())
                    elif "keys" in secret_data:
                        keys = secret_data["keys"]
                    else:
                        keys = [k for k in secret_data.keys() if k != "integration" 
                                and (k.isupper() or "KEY" in k.upper() or "SECRET" in k.upper())]
                    
                    # Store in ai_response
                    chat_history[i]["ai_response"]["secrets"] = {
                        "keys": keys,
                        "integration": integration
                    }
                    
                    record.chat_history = {"chat_history": chat_history}
                    db.commit()
                    db.close()
                    logger.info(f"💾 Saved secret metadata: {keys} for {integration}")
                    return True
            
            db.close()
            return False
            
        except Exception as e:
            logger.error(f"❌ Failed to save secret metadata: {e}")
            return False
    
    # ============================================================================
    # CHECKPOINT RESUME HELPERS - Easy data fetching for resumption
    # ============================================================================
    
    @staticmethod
    async def get_phase_data(project_id: int, phase: str) -> dict:
        """
        Get data for a specific phase from chat_history.
        Used for RESUME operations when continuing from a previous session.
        
        Args:
            project_id: Project ID
            phase: Phase name (e.g., "QA", "generation")
            
        Returns:
            Phase data dict or None
            
        Example:
            # Get QA phase questions for resume from previous session
            qa_data = await ChatHistoryService.get_phase_data(123, "QA")
            # Returns: {"follow_up_questions": [...]}
        """
        try:
            result = await asyncio.get_event_loop().run_in_executor(
                None,
                ChatHistoryService._get_phase_data_sync,
                project_id,
                phase
            )
            
            if result:
                logger.info(f"✅ Retrieved {phase} phase data for project {project_id}")
            else:
                logger.info(f"ℹ️ No {phase} phase data found for project {project_id}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Failed to retrieve {phase} phase data: {e}", exc_info=True)
            return None
    
    @staticmethod
    def _get_phase_data_sync(project_id: int, phase: str) -> dict:
        """Synchronous DB operation to retrieve phase data."""
        try:
            db = next(get_db())
            
            # Get chat history record
            record = db.query(ChatHistory).filter(
                ChatHistory.project_id == project_id
            ).first()
            
            db.close()
            
            if not record:
                return None
            
            # Find the most recent message for this phase
            chat_history = record.chat_history.get("chat_history", [])
            
            for message in reversed(chat_history):  # Search from most recent
                if message.get("phase") == phase:
                    return message.get("content", {})
            
            return None
            
        except Exception as e:
            logger.error(f"❌ Sync DB retrieve error for phase {phase}: {e}")
            raise


