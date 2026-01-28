import json
import logging
import threading
import re
from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime
import time
import asyncio
from langchain.memory import ConversationBufferWindowMemory
from langchain_core.messages import HumanMessage, AIMessage

logger = logging.getLogger(__name__)
# import services
from app.services.v1.context_history_service import context_history_service

from app.models.database import get_db
          
# Constants
CONVERSATIONS_DATA_DIR = "app/data/conversations"
MAX_MESSAGES = 16  # Keep last 16 messages (8 exchanges)

# Phase-based memory management
class MemoryPhase:
    BUSINESS = "business"
    QA = "qa" 
    WEB = "web"
    CHAT = "chat"
    FILES = "files"
    PROJECT_SUMMARY = "project_summary"


class ConversationMemoryService:
    """Memory service using LangChain's built-in memory functionality"""
    
    def __init__(self):
        # LangChain memory instances with thread safety
        self.langchain_memories: Dict[str, ConversationBufferWindowMemory] = {}
        self._memory_lock = threading.Lock()  # Thread safety for memory dictionary
        
        # O(1) Phase cache for fast retrieval
        self._phase_cache: Dict[str, Dict[str, str]] = {}  # {memory_key: {phase: content}}
        self._cache_lock = threading.Lock()  # Thread safety for phase cache
        
        # Track loaded memories to prevent repeated database calls
        self._loaded_memories: set = set()
        self._loaded_lock = threading.Lock()  # Thread safety for loaded tracking
        
        # File persistence
        self.memory_dir = Path(CONVERSATIONS_DATA_DIR)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.max_messages = MAX_MESSAGES
    
    def _sanitize_memory_key(self, memory_key: str) -> str:
        """Sanitize memory key to prevent path traversal attacks"""
        if not memory_key:
            raise ValueError("Memory key cannot be empty")
        
        # Remove any path separators and dangerous characters
        sanitized = re.sub(r'[^\w\-_]', '_', memory_key)
        
        # Ensure it doesn't start with dots or special characters
        sanitized = re.sub(r'^[._]+', '', sanitized)
        
        # Limit length to prevent extremely long filenames
        sanitized = sanitized[:50]
        
        if not sanitized:
            raise ValueError("Invalid memory key after sanitization")
        
        return sanitized
    
    def _get_phase_memory_key(self, project_uid: str, phase: str) -> str:
        """Generate phase-specific memory key - now uses project_uid only"""
        if not project_uid:
            raise ValueError("Project ID is required for phase-based memory")
        return self._sanitize_memory_key(project_uid)  # Same key for all phases

    def _get_memory_key(self, project_uid: str = None, phase: str = None) -> str:
        """Generate memory key - supports both legacy and phase-based"""
        if phase:
            return self._get_phase_memory_key(project_uid, phase)
        
        # Legacy support
        raw_key = project_uid
        return self._sanitize_memory_key(raw_key)

    def _get_memory_file_path(self, memory_key: str) -> Path:
        """Get file path for persisting memory (with sanitization)"""
        sanitized_key = self._sanitize_memory_key(memory_key)
        return self.memory_dir / f"project_{sanitized_key}.json"

    def _ensure_memory_loaded(self, memory_key: str, workspace_id: int, user_id: int) -> None:
        """Ensure memory is loaded from database exactly once (thread-safe, idempotent)"""
        # Check if already loaded to avoid repeated work
        with self._loaded_lock:
            if memory_key in self._loaded_memories:
                return  # Already loaded, nothing to do
        
        # Not loaded yet - trigger the loading process
        logger.info(f"🔄 Memory not loaded yet for {memory_key}, triggering load from database")
        # This will load from DB if needed and mark as loaded
        self._get_or_create_langchain_memory(memory_key, workspace_id, user_id)
    
    def _get_or_create_langchain_memory(self, memory_key: str, workspace_id: int, user_id: int) -> ConversationBufferWindowMemory:
        """Get or create LangChain buffer window memory (thread-safe)"""
        with self._memory_lock:
            if memory_key not in self.langchain_memories:
                self.langchain_memories[memory_key] = ConversationBufferWindowMemory(
                    k=8,
                    return_messages=True,
                    memory_key="chat_history"
                )
                logger.info(f"🧠 Created NEW LangChain memory for {memory_key}")
            
            # Get memory reference while still holding the lock
            memory = self.langchain_memories[memory_key]
                                    
        # Check if this memory has already been loaded to prevent repeated calls
        with self._loaded_lock:
            already_loaded = memory_key in self._loaded_memories
            
        # Only load from database if memory is empty AND not already attempted
        if not memory.chat_memory.messages and not already_loaded:
            logger.info(f"🔄 Memory is empty for {memory_key}, loading from database")
            try:
                db_loaded = self._load_existing_into_langchain_from_db(
                    project_uid=memory_key, 
                    memory_key=memory_key,
                    workspace_id= workspace_id,
                    user_id= user_id
                )
                
                # Fast file fallback only if DB fails and still empty
                if not db_loaded and not memory.chat_memory.messages:
                    logger.debug(f"📁 Fallback to file loading for {memory_key}")
                    self._load_existing_into_langchain_from_file(memory_key)
                    
            except Exception as e:
                logger.error(f"❌ Loading failed for {memory_key}: {e}")
                # Ensure memory is still usable even if loading fails
            finally:
                # Mark as loaded to prevent repeated attempts
                with self._loaded_lock:
                    self._loaded_memories.add(memory_key)
        elif already_loaded:
            logger.debug(f"✅ Memory loading already attempted for {memory_key}, skipping")
        else:
            logger.debug(f"✅ Memory already loaded for {memory_key} with {len(memory.chat_memory.messages)} messages, skipping database load")
            
        logger.info(f"✅ Memory loading completed for {memory_key} with {len(memory.chat_memory.messages)} messages")
        
        return memory

    def load_context_json_to_memory(self, project_uid: str, context_json: dict) -> bool:
        """
        Ultra-fast, reliable method to load context history JSON directly into LangChain memory.
        Priority-ordered loading with minimal overhead and maximum reliability.
        
        Args:
            project_uid: Project identifier for memory key generation
            context_json: Context history JSON with phases data
            
        Returns:
            bool: Success status of loading operation
        """
        # FAST VALIDATION: Fail fast on invalid input
        if not project_uid or not context_json:
            return False
        
        try:
            memory_key = self._sanitize_memory_key(project_uid)
            
            # PRE-VALIDATE: Check for any valid phase data before cleanup (no ordering needed)
            valid_phases = []
            for phase, phase_data in context_json.items():
                if (phase_data and isinstance(phase_data, dict) and 
                    phase_data.get('user_message') and phase_data.get('ai_response')):
                    valid_phases.append((phase, phase_data))
            
            if not valid_phases:
                return False  # No valid data to load
            
            # ATOMIC MEMORY REPLACEMENT: Single lock operation for speed
            with self._memory_lock:
                # Clean existing memory for this project only
                if memory_key in self.langchain_memories:
                    self.langchain_memories[memory_key].clear()
                    del self.langchain_memories[memory_key]
                
                # Create fresh memory instance
                langchain_memory = ConversationBufferWindowMemory(
                    k=8, return_messages=True, memory_key="chat_history"
                )
                self.langchain_memories[memory_key] = langchain_memory
            
            # ATOMIC CACHE REPLACEMENT: Single lock operation for speed  
            with self._cache_lock:
                self._phase_cache[memory_key] = {}
                
                # Direct batch loading - no individual lock operations
                for phase, phase_data in valid_phases:
                    user_message = phase_data['user_message']
                    ai_response = phase_data['ai_response']
                    
                    # Direct memory loading with phase prefix
                    langchain_memory.chat_memory.add_user_message(f"[PHASE:{phase}] {user_message}")
                    langchain_memory.chat_memory.add_ai_message(f"[PHASE:{phase}] {ai_response}")
                    
                    # Direct cache population (already in lock)
                    self._phase_cache[memory_key][phase] = f"User: {user_message}\nAssistant: {ai_response}"
            
            # FINALIZE: Mark as loaded to prevent auto-loading overhead
            langchain_memory._loaded = True
            
            logger.info(f"⚡ Priority JSON load: {len(valid_phases)} phases for {memory_key}")
            return True
            
        except Exception as e:
            logger.error(f"Fast JSON loading failed for {project_uid}: {e}")
            return False

    def _load_existing_into_langchain_from_db(self, project_uid=None, memory_key: str=None, workspace_id: int=None, user_id: int=None):
        """Load existing conversation from database - loads ALL context data simply and consistently"""
        try:
            if not project_uid and not memory_key:
                logger.warning("No project_uid or memory_key provided for DB loading")
                return False
            
            # Use memory_key as project_uid if project_uid not provided
            project_uid = project_uid or memory_key
            
            # Get ALL context data directly from database with retry
            max_retries = 2
            context_data = None
            
            for attempt in range(max_retries):
                try:
                    context_data = context_history_service.get_context_history(project_uid, user_id, workspace_id)
                    
                    if context_data:
                        logger.info(f"✅ DB fetch successful (attempt {attempt + 1})")
                        break  # Success - got data
                    else:
                        logger.warning(f"⚠️ DB returned empty context (attempt {attempt + 1}/{max_retries})")
                        if attempt < max_retries - 1:
                            time.sleep(0.5)
                            continue
                            
                except Exception as fetch_error:
                    logger.error(f"❌ DB fetch failed (attempt {attempt + 1}/{max_retries}): {fetch_error}")
                    if attempt < max_retries - 1:
                        time.sleep(1)
                        continue
                    else:
                        raise
            
            if not context_data:
                logger.info(f"📭 No context in DB for {project_uid} after {max_retries} attempts")
                return False
            
            logger.info(f"📦 DB returned {len(context_data)} phases for {project_uid}: {list(context_data.keys())}")
            
            langchain_memory = self.langchain_memories[memory_key]
            total_messages_loaded = 0
            
            # Load all phases data as they exist in database - no ordering needed
            for phase, phase_data in context_data.items():
                logger.info(f"🔍 Processing phase '{phase}': type={type(phase_data)}, is_dict={isinstance(phase_data, dict)}")
                
                if phase_data and isinstance(phase_data, dict):
                    # Handle phase with messages array structure
                    messages = phase_data.get('messages', [])
                    
                    logger.info(f"📨 Phase '{phase}' messages: type={type(messages)}, count={len(messages) if isinstance(messages, list) else 'N/A'}, structure_keys={list(phase_data.keys())}")
                    
                    if messages and isinstance(messages, list):
                        logger.info(f"✅ Phase '{phase}' has {len(messages)} message entries to process")
                        for idx, message_pair in enumerate(messages):
                            if isinstance(message_pair, dict):
                                user_message = message_pair.get('user_message', '').strip()
                                ai_response = message_pair.get('ai_response', '').strip()
                                
                                logger.debug(f"  Message {idx}: user_msg_len={len(user_message)}, ai_msg_len={len(ai_response)}, keys={list(message_pair.keys())}")
                                
                                if user_message and ai_response:
                                    # Add to LangChain memory with phase prefix for organization
                                    langchain_memory.chat_memory.add_user_message(f"[PHASE:{phase}] {user_message}")
                                    langchain_memory.chat_memory.add_ai_message(f"[PHASE:{phase}] {ai_response}")
                                    
                                    # Update phase cache for fast retrieval
                                    self._update_phase_cache(memory_key, phase, user_message, ai_response)
                                    total_messages_loaded += 2  # user + ai messages
                                else:
                                    logger.warning(f"⚠️ Message {idx} in phase '{phase}' missing content: user_msg={bool(user_message)}, ai_msg={bool(ai_response)}")
                            else:
                                logger.warning(f"⚠️ Message {idx} in phase '{phase}' is not a dict: {type(message_pair)}")
                    else:
                        logger.warning(f"⚠️ Phase '{phase}' has no valid messages array - empty or wrong type")
                else:
                    logger.warning(f"⚠️ Phase '{phase}' data is invalid or empty")
                                    
                        
            
            if total_messages_loaded > 0:
                logger.info(f"✅ Loaded {total_messages_loaded} messages from DB for {project_uid}")
                return True
            else:
                logger.warning(f"⚠️ DB had {len(context_data)} phases but no valid messages for {project_uid}")
                return False
            
        except Exception as e:
            logger.error(f"❌ DB load failed for {memory_key}: {e}")
            return False

    def _load_existing_into_langchain_from_file(self, memory_key: str):
        """Load existing conversation from file into LangChain memory with database fallback"""
        try:
            existing_messages = self._load_memory_from_file(memory_key)
            if existing_messages:
                langchain_memory = self.langchain_memories[memory_key]
                
                # Add messages to LangChain memory
                for msg in existing_messages:
                    if msg["type"] == "human":
                        langchain_memory.chat_memory.add_user_message(msg["content"])
                    elif msg["type"] == "ai":
                        langchain_memory.chat_memory.add_ai_message(msg["content"])
                
                logger.info(f"📁 Loaded {len(existing_messages)} messages into LangChain memory for {memory_key}")
        except Exception as e:
            logger.error(f"Failed to load existing conversation into LangChain: {e}")

    def get_memory(self, project_uid: str = None, workspace_id: int = None, user_id: int = None) -> List[Dict]:
        """Get memory messages (for backward compatibility)"""
        memory_key = self._get_memory_key(project_uid)
        langchain_memory = self._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)

        # Convert LangChain messages to old format
        messages = []
        for msg in langchain_memory.chat_memory.messages:
            if isinstance(msg, HumanMessage):
                messages.append({
                    "type": "human",
                    "content": msg.content,
                    "timestamp": datetime.now().isoformat()
                })
            elif isinstance(msg, AIMessage):
                messages.append({
                    "type": "ai",
                    "content": msg.content,
                    "timestamp": datetime.now().isoformat()
                })
        
        return messages

    def add_conversation_turn(self,user_message: str, ai_response: str, project_uid: str = None, project_id: int = None, phase: str = None, user_id: int = None, workspace_id: int = None):
        """Add a complete conversation turn using LangChain memory"""
        try:
            logger.info(f"🔵 add_conversation_turn called - project_uid: {project_uid}, phase: {phase}, project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}")
            logger.info(f"📥 Input: user_message length={len(user_message)}, ai_response length={len(ai_response)}")
            
            # Use phase-based memory if phase is provided
            if phase:
                memory_key = self._get_phase_memory_key(project_uid, phase)
            else:
                # Legacy support
                memory_key = self._get_memory_key(project_uid)

            langchain_memory = self._get_or_create_langchain_memory(memory_key=memory_key, workspace_id=workspace_id, user_id=user_id)

            # Add to LangChain memory with phase metadata
            if phase:
                # Add phase info to message content for efficient filtering
                user_msg_with_phase = f"[PHASE:{phase}] {user_message}"
                ai_msg_with_phase = f"[PHASE:{phase}] {ai_response}"
                langchain_memory.chat_memory.add_user_message(user_msg_with_phase)
                langchain_memory.chat_memory.add_ai_message(ai_msg_with_phase)
                
                # O(1) cache update
                self._update_phase_cache(memory_key, phase, user_message, ai_response)
            else:
                # Legacy messages without phase
                langchain_memory.chat_memory.add_user_message(user_message)
                langchain_memory.chat_memory.add_ai_message(ai_response)
            
            # Also persist to file for backup
            self._persist_to_file(memory_key, user_message, ai_response, phase)
            
            # Save to context history service (non-blocking but reliable with retry for critical phases)
            if phase and project_uid:
                try:
                    # Validate required parameters
                    if project_id is None or user_id is None or workspace_id is None:
                        logger.error(f"❌ Missing required parameters for context history save - project_uid: {project_uid}, project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}, phase: {phase}")
                        return
                    
                    context_data = {
                        "user_message": user_message,
                        "ai_response": ai_response,
                        "phase": phase,
                        "timestamp": datetime.now().isoformat(),
                        "project_uid": project_uid
                    }
                    
                    # All phases are critical - require verification and synchronous completion
                    # Use Event to track success/failure without blocking unnecessarily
                    save_success = threading.Event()
                    save_error_container = {"error": None}
                    
                    # Run async save in a safe background thread with retry and verification
                    def _safe_async_save_with_retry():
                        max_retries = 2  # Always retry once (2 attempts total) for all phases
                        for attempt in range(max_retries):
                            try:
                                asyncio.run(
                                    context_history_service.save_context_phase(
                                        project_uid, project_id, user_id, workspace_id, phase, context_data
                                    )
                                )
                                logger.info(f"✅ Context saved to DB for {project_uid} phase={phase} (attempt {attempt + 1})")
                                
                                # Verify the save by attempting to read it back (all phases are critical)
                                time.sleep(0.5)  # Brief delay to ensure DB commit
                                verify_data = context_history_service.get_context_history(project_uid, user_id, workspace_id)
                                if verify_data and phase in verify_data:
                                    logger.info(f"✅ VERIFIED: Phase '{phase}' successfully saved and retrieved from DB")
                                    save_success.set()  # Signal success
                                    return
                                else:
                                    logger.warning(f"⚠️ VERIFY FAILED: Phase '{phase}' not found after save (attempt {attempt + 1})")
                                    if attempt < max_retries - 1:
                                        continue  # Retry
                                    else:
                                        error = ValueError(f"Phase '{phase}' save verification failed after {max_retries} attempts")
                                        save_error_container["error"] = error
                                        return
                                    
                            except Exception as save_error:
                                logger.error(f"❌ Background save failed for {project_uid} phase={phase} (attempt {attempt + 1}): {save_error}")
                                if attempt < max_retries - 1:
                                    logger.info(f"🔄 Retrying save for phase '{phase}' (attempt {attempt + 2}/{max_retries})")
                                    time.sleep(1)  # Wait before retry
                                else:
                                    logger.error(f"❌ CRITICAL FAILURE: Phase '{phase}' save failed after {max_retries} attempts")
                                    save_error_container["error"] = ValueError(f"Phase '{phase}' save failed after {max_retries} attempts: {save_error}")
                                    return
                    
                    # Execute in background thread
                    save_thread = threading.Thread(target=_safe_async_save_with_retry, daemon=False)
                    save_thread.start()
                    
                    # Wait for success event or thread completion
                    # Only apply timeout if save doesn't complete successfully
                    if not save_success.wait(timeout=10):  # Wait up to 10s for success signal
                        # Timeout occurred - thread didn't signal success in time
                        if save_thread.is_alive():
                            logger.error(f"❌ CRITICAL TIMEOUT: Phase '{phase}' save thread timed out after 10s")
                            raise TimeoutError(f"Phase '{phase}' save timed out after 10 seconds")
                    
                    # Check if there was an error during save
                    if save_error_container["error"]:
                        raise save_error_container["error"]
                
                except Exception as e:
                    logger.error(f"❌ Failed to schedule DB save: {e}")
                    raise  # Re-raise to prevent silent failure
            
        except Exception as e:
            logger.error(f"❌ Failed to add conversation turn: {e}")
            raise  # Re-raise to prevent silent failure

    def get_conversation_context(self, project_uid: str = None, workspace_id: int = None, user_id: int = None) -> str:
        """Get formatted conversation context - clean project-based approach"""
        try:
            # Use project_uid as primary key for clean caching
            memory_key = self._get_memory_key(project_uid)
            langchain_memory = self._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)
            
            # Get messages from LangChain memory
            messages = langchain_memory.chat_memory.messages

            logger.info(f"🧠 Retrieved {len(messages)} messages from LangChain memory for {memory_key}")
            
            if not messages:
                logger.info(f"🧠 No cached context found for project {memory_key}")
                return ""
            
            # Format conversation context (recent messages)
            context_lines = []
            # Take last 60 messages for context (60 exchanges)
            recent_messages = messages[-60:] if len(messages) > 60 else messages

            for msg in recent_messages:
                if isinstance(msg, HumanMessage):
                    content = msg.content[:60000] + "..." if len(msg.content) > 60000 else msg.content
                    context_lines.append(f"User: {content}")
                elif isinstance(msg, AIMessage):
                    content = msg.content[:60000] + "..." if len(msg.content) > 60000 else msg.content
                    context_lines.append(f"Assistant: {content}")
            
            context = "\n".join(context_lines) if context_lines else ""
            logger.info(f"🧠 Retrieved cached context for project {memory_key} ({len(messages)} messages)")
            return context
            
        except Exception as e:
            logger.error(f"Failed to get conversation context: {e}")
            return ""

    def get_conversation_history(self, project_uid: str = None, workspace_id: int = None, user_id: int = None) -> dict:
        """Get full conversation history from LangChain memory"""
        try:
            memory_key = self._get_memory_key(project_uid)
            langchain_memory = self._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)
            
            messages = []
            for msg in langchain_memory.chat_memory.messages:
                if isinstance(msg, HumanMessage):
                    messages.append({
                        "type": "human",
                        "content": msg.content,
                        "timestamp": datetime.now().isoformat()
                    })
                elif isinstance(msg, AIMessage):
                    messages.append({
                        "type": "ai",
                        "content": msg.content,
                        "timestamp": datetime.now().isoformat()
                    })
            
            return {
                "memory_key": memory_key,
                "project_uid": project_uid,
                "messages": messages,
                "message_count": len(messages)
            }
        except Exception as e:
            logger.error(f"Failed to get conversation history: {e}")
            return {"messages": [], "message_count": 0}

    def clear_conversation(self, project_uid: str = None):
        """Clear conversation from LangChain memory (thread-safe)"""
        try:
            memory_key = self._get_memory_key(project_uid)

            # Clear from LangChain memory (thread-safe)
            with self._memory_lock:
                if memory_key in self.langchain_memories:
                    self.langchain_memories[memory_key].clear()
                    del self.langchain_memories[memory_key]
            
            # Clear loaded flag to allow fresh loading next time
            with self._loaded_lock:
                self._loaded_memories.discard(memory_key)
            
            # Remove file
            file_path = self._get_memory_file_path(memory_key)
            if file_path.exists():
                file_path.unlink()
            
            logger.info(f"🗑️ Cleared LangChain memory for {memory_key}")
        except Exception as e:
            logger.error(f"Failed to clear conversation: {e}")
    
    def cleanup_old_memories(self, max_age_hours: int = 24):
        """Clean up old memory instances and files (thread-safe)"""
        try:
            current_time = time.time()
            cleaned_count = 0
            keys_to_remove = []
            
            # Clean up old files
            for file_path in self.memory_dir.glob("project_*.json"):
                file_age = current_time - file_path.stat().st_mtime
                if file_age > (max_age_hours * 3600):
                    # Extract and sanitize memory key from filename
                    memory_key = file_path.stem.replace("project_", "")
                    try:
                        sanitized_key = self._sanitize_memory_key(memory_key)
                        keys_to_remove.append(sanitized_key)
                        
                        # Remove file
                        file_path.unlink()
                        cleaned_count += 1
                    except ValueError:
                        # Skip invalid memory keys
                        logger.warning(f"Skipping cleanup of invalid memory key: {memory_key}")
                        continue
            
            # Remove from memory dictionary (thread-safe)
            if keys_to_remove:
                with self._memory_lock:
                    for memory_key in keys_to_remove:
                        if memory_key in self.langchain_memories:
                            del self.langchain_memories[memory_key]
            
            if cleaned_count > 0:
                logger.info(f"🧹 Cleaned up {cleaned_count} old memory files")
                
        except Exception as e:
            logger.error(f"Failed to cleanup old memories: {e}")

    def _load_memory_from_file(self, memory_key: str) -> List[Dict]:
        """Load memory from file"""
        try:
            file_path = self._get_memory_file_path(memory_key)
            
            if not file_path.exists():
                return []
            
            # Read and parse JSON file
            file_content = file_path.read_text(encoding="utf-8")
            conversation_data = json.loads(file_content)
            
            return conversation_data.get("messages", [])
        except Exception as e:
            logger.error(f"Failed to load memory from file: {e}")
            return []
    
    def _persist_to_file(self, memory_key: str, user_message: str, ai_response: str, phase: str = None):
        """Persist conversation to file as backup with phase support"""
        try:
            file_path = self._get_memory_file_path(memory_key)
            
            # Load existing data or create new
            if file_path.exists():
                file_content = file_path.read_text(encoding="utf-8")
                data = json.loads(file_content)
            else:
                data = {
                    "messages": [],
                    "last_updated": "",
                    "message_count": 0
                }
            
            # Add new messages with phase metadata
            timestamp = datetime.now().isoformat()
            data["messages"].extend([
                {
                    "type": "human",
                    "content": user_message,
                    "timestamp": timestamp,
                    "phase": phase or "legacy"
                },
                {
                    "type": "ai",
                    "content": ai_response,
                    "timestamp": timestamp,
                    "phase": phase or "legacy"
                }
            ])
            
            # Keep only recent messages in file too
            if len(data["messages"]) > self.max_messages:
                data["messages"] = data["messages"][-self.max_messages:]
            
            data["last_updated"] = timestamp
            data["message_count"] = len(data["messages"])
            
            # Save to file
            file_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to persist conversation: {e}")
    
    def _save_memory_to_file(self, memory_key: str, messages: List[Dict]):
        """Save memory to file (for backward compatibility)"""
        try:
            file_path = self._get_memory_file_path(memory_key)
            
            # Prepare conversation data
            conversation_data = {
                "messages": messages,
                "last_updated": datetime.now().isoformat(),
                "message_count": len(messages)
            }
            
            # Write to JSON file
            file_path.write_text(json.dumps(conversation_data, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to save memory to file: {e}")
    
    def get_memory_stats(self) -> dict:
        """Get LangChain memory statistics (thread-safe)"""
        with self._memory_lock:
            active_memories = len(self.langchain_memories)
        
        return {
            "active_langchain_memories": active_memories,
            "memory_type": "ConversationBufferWindowMemory",
            "window_size": 8,
            "max_messages": self.max_messages
        }

    # Phase-Based Memory - Core Methods Only
    def get_phase_memory(self, project_uid: str, phase: str, workspace_id: int = None, user_id: int = None) -> str:
        """Get phase context with O(1) retrieval via cache"""
        memory_key = self._get_phase_memory_key(project_uid, phase)
        
        # CONSISTENCY FIX: Ensure memory is loaded ONCE before cache access
        # This prevents partial loads when multiple phases are requested
        self._ensure_memory_loaded(memory_key, workspace_id, user_id)
        
        # O(1) cache lookup
        with self._cache_lock:
            if memory_key in self._phase_cache and phase in self._phase_cache[memory_key]:
                return self._phase_cache[memory_key][phase]
        
        # Cache miss - build cache for this memory_key
        self._rebuild_phase_cache(memory_key, workspace_id=workspace_id, user_id=user_id)
        
        # O(1) retrieval after cache build
        with self._cache_lock:
            return self._phase_cache.get(memory_key, {}).get(phase, "")
    


    def replace_phase_memory(self, project_id: int, project_uid: str, phase: str, user_message: str, ai_response: str, user_id: int = None, workspace_id: int = None):
        """Replace phase content efficiently - removes old phase messages and adds new"""
        memory_key = self._get_phase_memory_key(project_uid, phase)
        
        # Get existing memory
        langchain_memory = self._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)
        
        # Filter out old messages of this phase
        filtered_messages = []
        for msg in langchain_memory.chat_memory.messages:
            if isinstance(msg, (HumanMessage, AIMessage)):
                # Keep messages that don't belong to this phase
                if not msg.content.startswith(f"[PHASE:{phase}]"):
                    filtered_messages.append(msg)
        
        # Clear and reload with filtered messages
        langchain_memory.chat_memory.clear()
        for msg in filtered_messages:
            if isinstance(msg, HumanMessage):
                langchain_memory.chat_memory.add_user_message(msg.content)
            elif isinstance(msg, AIMessage):
                langchain_memory.chat_memory.add_ai_message(msg.content)
        
        # Add new phase content
        user_msg_with_phase = f"[PHASE:{phase}] {user_message}"
        ai_msg_with_phase = f"[PHASE:{phase}] {ai_response}"
        langchain_memory.chat_memory.add_user_message(user_msg_with_phase)
        langchain_memory.chat_memory.add_ai_message(ai_msg_with_phase)
        
        # O(1) cache replacement
        self._replace_phase_cache(memory_key, phase, user_message, ai_response)
        
        # Also update file
        self._persist_to_file(memory_key, user_message, ai_response, phase)
        
        # Save to context history service (non-blocking but reliable) - replace existing phase data
        if phase and project_uid:
            try:                    
                context_data = {
                    "user_message": user_message,
                    "ai_response": ai_response,
                    "phase": phase,
                    "timestamp": datetime.now().isoformat(),
                    "project_uid": project_uid,
                    "action": "replace"
                }
                
                # Run async save in a safe background thread with retry
                def _safe_async_save():
                    max_retries = 2
                    for attempt in range(max_retries):
                        try:
                            asyncio.run(
                                context_history_service.save_context_phase(
                                    project_uid, project_id, user_id, workspace_id, phase, context_data
                                )
                            )
                            logger.info(f"✅ Replaced phase saved to DB for {project_uid} phase={phase} (attempt {attempt + 1})")
                            return
                        except Exception as save_error:
                            logger.error(f"❌ Background replace save failed for {project_uid} (attempt {attempt + 1}): {save_error}")
                            if attempt < max_retries - 1:
                                logger.info(f"🔄 Retrying replace save (attempt {attempt + 2}/{max_retries})")
                                time.sleep(1)
                            else:
                                logger.error(f"❌ Replace save failed after {max_retries} attempts")
                
                # Execute in background thread
                save_thread = threading.Thread(target=_safe_async_save, daemon=True)
                save_thread.start()
            except Exception as e:
                logger.error(f"❌ Failed to schedule replaced context save: {e}")
        
        logger.info(f"🔄 Replaced phase {phase} content for project {project_uid}")

    def clear_phase_memory(self, project_uid: str, phase: str, workspace_id: int, user_id: int):
        """Clear specific phase memory - removes only phase messages from shared file"""
        memory_key = self._get_phase_memory_key(project_uid, phase)
        
        # Get existing memory and filter out phase messages
        langchain_memory = self._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)
        
        # Filter out messages of this phase
        filtered_messages = []
        for msg in langchain_memory.chat_memory.messages:
            if isinstance(msg, (HumanMessage, AIMessage)):
                # Keep messages that don't belong to this phase
                if not msg.content.startswith(f"[PHASE:{phase}]"):
                    filtered_messages.append(msg)
        
        # Clear and reload with filtered messages
        langchain_memory.chat_memory.clear()
        for msg in filtered_messages:
            if isinstance(msg, HumanMessage):
                langchain_memory.chat_memory.add_user_message(msg.content)
            elif isinstance(msg, AIMessage):
                langchain_memory.chat_memory.add_ai_message(msg.content)
        
        # O(1) cache clear
        self._clear_phase_cache(memory_key, phase)
        
        # Update file by removing phase messages
        file_path = self._get_memory_file_path(memory_key)
        if file_path.exists():
            try:
                file_content = file_path.read_text(encoding="utf-8")
                data = json.loads(file_content)
                
                # Filter out phase messages from file
                filtered_file_messages = [
                    msg for msg in data.get("messages", [])
                    if msg.get("phase") != phase
                ]
                
                data["messages"] = filtered_file_messages
                data["last_updated"] = datetime.now().isoformat()
                data["message_count"] = len(filtered_file_messages)
                
                file_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            except Exception as e:
                logger.error(f"Failed to update file after phase clear: {e}")
        
        logger.info(f"🗑️ Cleared phase {phase} for project {project_uid}")
    
    def _clear_phase_cache(self, memory_key: str, phase: str = None):
        """Clear phase cache - O(1) operation"""
        try:
            with self._cache_lock:
                if memory_key in self._phase_cache:
                    if phase:
                        # Clear specific phase
                        self._phase_cache[memory_key].pop(phase, None)
                    else:
                        # Clear all phases for this memory key
                        del self._phase_cache[memory_key]
            
            # If clearing all phases, clear memory completely for fresh reload
            if not phase:  # Clearing all phases
                with self._memory_lock:
                    if memory_key in self.langchain_memories:
                        memory_instance = self.langchain_memories[memory_key] 
                        memory_instance.clear()
                        logger.info(f"🔄 Cleared memory for {memory_key} after full cache clear")
                
                # Clear loaded flag to allow fresh loading
                with self._loaded_lock:
                    self._loaded_memories.discard(memory_key)
                        
        except Exception as e:
            logger.error(f"Failed to clear phase cache: {e}")

    def get_all_phases_memory(self, project_uid: str, workspace_id: int, user_id: int) -> str:
        """Get all phase contexts combined efficiently"""
        try:
            contexts = []
            
            # Get all phases in order: BUSINESS, QA, WEB, CHAT, FILES
            for phase in [MemoryPhase.BUSINESS, MemoryPhase.QA, MemoryPhase.WEB, MemoryPhase.CHAT, MemoryPhase.FILES]:
                phase_context = self.get_phase_memory(project_uid, phase, workspace_id=workspace_id, user_id=user_id)
                if phase_context.strip():
                    contexts.append(f"[{phase.upper()} CONTEXT]\n{phase_context}")
            
            return "\n\n".join(contexts) if contexts else ""
            
        except Exception as e:
            logger.error(f"Failed to get all phases memory for {project_uid}: {e}")
            return ""
        
    def get_all_phases_memory_new(self, project_uid: str, workspace_id: int, user_id: int) -> str:
        """Get all context data directly from database - returns JSON string"""
        try:
            # Log parameters for debugging
            logger.info(f"🔍 get_all_phases_memory_new called with project_uid={project_uid}, user_id={user_id}, workspace_id={workspace_id}")
            
            # Fetch all context history from database with retry
            max_retries = 2
            context_data = None
            
            for attempt in range(max_retries):
                try:
                    context_data = context_history_service.get_context_history(project_uid, user_id, workspace_id)
                    
                    if context_data:
                        logger.info(f"✅ Context fetch successful (attempt {attempt + 1})")
                        break
                    else:
                        logger.warning(f"⚠️ Empty context returned (attempt {attempt + 1}/{max_retries})")
                        if attempt < max_retries - 1:
                            time.sleep(0.5)
                            continue
                            
                except Exception as fetch_error:
                    logger.error(f"❌ Context fetch failed (attempt {attempt + 1}/{max_retries}): {fetch_error}")
                    if attempt < max_retries - 1:
                        time.sleep(1)
                        continue
                    else:
                        raise
            
            if not context_data:
                logger.warning(f"⚠️ No context data found in database for project_uid={project_uid} after {max_retries} attempts")
                return ""
            
            # Convert dict to JSON string
            context_json_string = json.dumps(context_data, indent=2, ensure_ascii=False)
            logger.info(f"📦 Fetched all context data from DB for {project_uid} - {len(context_json_string)} chars")
            return context_json_string
            
        except Exception as e:
            logger.error(f"❌ Error getting context from DB for project_uid={project_uid}: {e}", exc_info=True)
            return ""
    
    def get_all_context_phases(self, project_uid: str, workspace_id: int, user_id: int) -> str:
        """Get ALL context data from database without filtering - returns complete JSON as string"""
        try:
            logger.info(f"🔍 get_all_context_phases called with project_uid={project_uid}, user_id={user_id}, workspace_id={workspace_id}")
            
            # Get ALL raw context data directly from database with retry
            max_retries = 2
            context_data = None
            
            for attempt in range(max_retries):
                try:
                    context_data = context_history_service.get_context_history(project_uid, user_id, workspace_id)
                    
                    if context_data:
                        logger.info(f"✅ Context fetch successful (attempt {attempt + 1})")
                        break
                    else:
                        logger.warning(f"⚠️ Empty context returned (attempt {attempt + 1}/{max_retries})")
                        if attempt < max_retries - 1:
                            time.sleep(0.5)
                            continue
                            
                except Exception as fetch_error:
                    logger.error(f"❌ Context fetch failed (attempt {attempt + 1}/{max_retries}): {fetch_error}")
                    if attempt < max_retries - 1:
                        time.sleep(1)
                        continue
                    else:
                        raise
            
            if not context_data:
                logger.info(f"📭 No context data found in database for {project_uid} after {max_retries} attempts")
                return ""
            
            # Convert entire JSON to formatted string WITHOUT filtering anything
            # This preserves all data exactly as stored in database
            try:
                # Pretty print JSON with indentation for readability
                context_json_string = json.dumps(context_data, indent=2, ensure_ascii=False)
                logger.info(f"✅ Loaded ALL context from DB for {project_uid} - {len(context_json_string)} chars (unfiltered)")
                logger.info(f"📊 Phases in context: {list(context_data.keys())}")
                return context_json_string
            except Exception as json_error:
                logger.error(f"❌ JSON serialization failed: {json_error}")
                # Fallback: convert to string representation
                context_string = str(context_data)
                logger.info(f"✅ Using string representation - {len(context_string)} chars")
                return context_string
                
        except Exception as e:
            logger.error(f"❌ Error getting all context phases for project_uid={project_uid}: {e}", exc_info=True)
            return ""
    
    # O(1) Cache Management Methods
    def _update_phase_cache(self, memory_key: str, phase: str, user_message: str, ai_response: str):
        """Update phase cache with new content - O(1) operation"""
        try:
            with self._cache_lock:
                if memory_key not in self._phase_cache:
                    self._phase_cache[memory_key] = {}
                
                # Append to existing phase content
                existing = self._phase_cache[memory_key].get(phase, "")
                new_content = f"User: {user_message}\nAssistant: {ai_response}"
                
                if existing:
                    self._phase_cache[memory_key][phase] = f"{existing}\n{new_content}"
                else:
                    self._phase_cache[memory_key][phase] = new_content
                    
        except Exception as e:
            logger.error(f"Failed to update phase cache: {e}")
    
    def _replace_phase_cache(self, memory_key: str, phase: str, user_message: str, ai_response: str):
        """Replace phase cache content - O(1) operation"""
        try:
            with self._cache_lock:
                if memory_key not in self._phase_cache:
                    self._phase_cache[memory_key] = {}
                
                # Replace entire phase content
                self._phase_cache[memory_key][phase] = f"User: {user_message}\nAssistant: {ai_response}"
                    
        except Exception as e:
            logger.error(f"Failed to replace phase cache: {e}")
    
    def _rebuild_phase_cache(self, memory_key: str, workspace_id: int = None, user_id: int = None):
        """Rebuild phase cache from LangChain memory - called once on cache miss"""
        try:
            langchain_memory = self._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)
            
            # Build phase content map
            phase_contents = {}
            
            for msg in langchain_memory.chat_memory.messages:
                if isinstance(msg, HumanMessage):
                    # Check if message has phase prefix
                    for phase in [MemoryPhase.BUSINESS, MemoryPhase.QA, MemoryPhase.WEB, MemoryPhase.CHAT, MemoryPhase.FILES]:
                        if msg.content.startswith(f"[PHASE:{phase}]"):
                            clean_content = msg.content[len(f"[PHASE:{phase}] "):]
                            if phase not in phase_contents:
                                phase_contents[phase] = []
                            phase_contents[phase].append(f"User: {clean_content}")
                            break
                            
                elif isinstance(msg, AIMessage):
                    # Check if message has phase prefix
                    for phase in [MemoryPhase.BUSINESS, MemoryPhase.QA, MemoryPhase.WEB, MemoryPhase.CHAT, MemoryPhase.FILES]:
                        if msg.content.startswith(f"[PHASE:{phase}]"):
                            clean_content = msg.content[len(f"[PHASE:{phase}] "):]
                            if phase not in phase_contents:
                                phase_contents[phase] = []
                            phase_contents[phase].append(f"Assistant: {clean_content}")
                            break
            
            # Update cache
            with self._cache_lock:
                self._phase_cache[memory_key] = {}
                for phase, lines in phase_contents.items():
                    self._phase_cache[memory_key][phase] = "\n".join(lines)
                    
            logger.info(f"🏗️ Rebuilt phase cache for {memory_key} with {len(phase_contents)} phases")
            
        except Exception as e:
            logger.error(f"Failed to rebuild phase cache: {e}")
            # Ensure cache exists even on error
            with self._cache_lock:
                if memory_key not in self._phase_cache:
                    self._phase_cache[memory_key] = {}

# Global service instance using LangChain
memory_service = ConversationMemoryService()

