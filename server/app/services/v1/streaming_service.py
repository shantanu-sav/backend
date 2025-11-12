import asyncio
import json
import logging
import threading
from pathlib import Path
from typing import AsyncGenerator, List
import time
import copy

from app.core.constants import GITHUB_REPO_PREFIX
from app.core.redis_client import redis_client
from app.core.redis_handlers import StreamHandler, HeartbeatHandler

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from langchain_core.callbacks import AsyncCallbackHandler

from app.utils.model_manager import ModelManager
from app.utils.file_upload import FileUploadUtils
#deployment imports
from deployment.deploy import ReactNodeDeployer
from deployment.vcl.robust_vercel_deployer import VercelDeployer

#import prompts
from app.prompts.v1.discussion_prompt import DiscussionPrompts
from app.prompts.v1.website_generation import SystemPrompts
from app.prompts.v1.inspector_prompt import InspectorPrompt
from app.prompts.v1.static_website_generation import StaticPromptHandler

# import service
from app.services.v1.session_service import SessionService
from .memory_service import memory_service
from .stream_parser_service import StreamingContentParser
from .memory_service import MemoryPhase
from .screenshot_service import ScreenshotService
from .git_service import git_service
from app.services.v1.project_service import ProjectService

#import models
from app.models.project import Project
from app.models.files_upload import FileUpload
from app.models.deployment import Deployment, DeploymentStatus
from app.schemas.v1.session import CheckpointStatus
# Import database service
from app.services.v1.project_database_service import project_database_service

#
from deployment.code_utils import copy_inspector_js

logger = logging.getLogger(__name__)

# Import constants from shared module
from app.core.constants import (
    STATIC_FILES_PATH, 
    MAX_FILE_SIZE_BYTES, 
    ALLOWED_FILE_EXTENSIONS,
    MAX_UPLOADED_FILE_SIZE_BYTES,
    SSE_HEARTBEAT_INTERVAL
)
from app.core.config import settings

class SSECallbackHandler(AsyncCallbackHandler):
    """Efficient streaming handler inspired by bolt.diy"""
    
    def __init__(self, queue: asyncio.Queue):
        self.queue = queue
    
    async def on_llm_new_token(self, token: str, **kwargs) -> None:
        """Stream token immediately"""
        await self.queue.put({"type": "token", "content": token})
    
    async def on_llm_error(self, error: Exception, **kwargs) -> None:
        """Handle errors"""
        await self.queue.put({"type": "error", "content": str(error)})
    
    async def on_llm_end(self, response, **kwargs) -> None:
        """Signal completion"""
        await self.queue.put({"type": "done"})


class StreamingService:
    """Service for handling streaming generation with LangChain memory"""
    
    # Thread-safe session tracking for cleanup
    _session_access = {}  # session_key -> last_access_time
    _session_lock = threading.Lock()  # Thread safety for session tracking
    
    # Simple session tracking for cleanup
    @classmethod
    def _track_session(cls, project_uid: str = None):
        """Track session access for simple cleanup (thread-safe)"""
        session_key = f"{project_uid}"
        with cls._session_lock:
            cls._session_access[session_key] = time.time()
    
    @classmethod
    def _simple_cleanup(cls):
        """Simple cleanup of old session tracking (1 hour) - thread-safe"""
        current_time = time.time()
        
        with cls._session_lock:
            old_sessions = [
                key for key, last_access in cls._session_access.items()
                if current_time - last_access > 3600  # 1 hour
            ]
            
            for session_key in old_sessions:
                cls._session_access.pop(session_key, None)
        
        if old_sessions:
            logger.info(f"🧹 Cleaned up {len(old_sessions)} old session tracking entries")
    
    @staticmethod
    async def stream_from_redis(
        project_uid: str,
        user_id: int,
        last_event_id: str = None
    ) -> AsyncGenerator[str, None]:
        """
        Stream events from Redis Stream + Pub/Sub.
        
        Two-phase streaming:
        - Phase A: Replay missed events from Redis Stream (if last_event_id provided)
        - Phase B: Subscribe to Pub/Sub for real-time events
        
        Args:
            project_uid: Project UID (used as session identifier)
            user_id: User ID for ownership verification
            last_event_id: Last received event ID for resume (optional)
        
        Yields:
            SSE formatted events: "data: {...}\n\n"
        """
        from app.core.redis_client import get_redis
        from app.services.v1.session_service import SessionService
        import asyncio
        
        # DEBUG: Log exactly what we received
        logger.info(f"🔍 stream_from_redis called with: project_uid={project_uid}, user_id={user_id}, last_event_id={last_event_id!r} (type: {type(last_event_id).__name__})")
        
        redis = await get_redis()
        heartbeat_handler = HeartbeatHandler(interval=SSE_HEARTBEAT_INTERVAL)
        
        try:
            # Send immediate acknowledgment to client
            ack_event = {
                "type": "connected",
                "data": {"message": "Stream connected", "project_uid": project_uid}
            }
            yield f"id: 0-0\n"
            yield f"event: connected\n"
            yield f"data: {json.dumps(ack_event['data'])}\n\n"
            
            # Verify session ownership
            session = await SessionService.get_session(project_uid)
            if not session or session.user_id != user_id:
                error_event = {
                    "event": "error",
                    "data": {"message": "Unauthorized access to session", "error": True}
                }
                yield f"data: {json.dumps(error_event)}\n\n"
                return
            
            # Send status update
            status_event = {
                "type": "status",
                "data": {
                    "status": session.status.value,
                    "message": f"Generation {session.status.value}",
                    "progress": session.progress
                }
            }
            yield f"id: status-{int(time.time())}\n"
            yield f"event: status\n"
            yield f"data: {json.dumps(status_event['data'])}\n\n"
            
            # DEBUG: Check last_event_id truthiness
            logger.info(f"🔍 Before replay check: last_event_id={last_event_id!r}, bool={bool(last_event_id)}")
            
            # Phase A: Replay events from Stream
            # ONLY replay when resuming (last_event_id is provided)
            # For NEW generations, skip replay and go straight to live streaming
            if last_event_id:
                logger.info(f"📼 Resuming session - replaying ALL events from beginning (client last_event_id: {last_event_id})")
                
                # Initialize handlers
                stream_handler = StreamHandler(redis_client)
                heartbeat_handler = HeartbeatHandler(interval=SSE_HEARTBEAT_INTERVAL)
                
                # Check if stream exists first
                try:
                    stream_info = await stream_handler.get_stream_info(project_uid)
                    total_events = stream_info.get('length', 0)
                    logger.info(f"📊 Redis Stream 'events:{project_uid}' has {total_events} total events")
                except Exception as e:
                    logger.warning(f"⚠️ Stream 'events:{project_uid}' doesn't exist yet or error getting info: {e}")
                    total_events = 0
                
                if total_events > 0:
                    # Read events from last_event_id (can be "0-0" for all events or specific ID for resume)
                    logger.info(f"🔍 Reading events from '{last_event_id}' ({total_events} total events)...")
                    events = await stream_handler.read_all_events(
                        project_uid, 
                        last_event_id=last_event_id,
                        max_count=5000
                    )
                    
                    logger.info(f"📦 Retrieved {len(events)} events from Redis Stream")
                    
                    if events:
                        replay_count = 0
                        batch = []
                        batch_size = 10  # Send events in batches of 10 for faster delivery
                        
                        for event_id, event_data in events:
                            try:
                                sse_event = {
                                    "event": event_data["type"],
                                    "data": event_data["data"]
                                }
                                
                                # Add to batch
                                batch.append(f"id: {event_id}\nevent: {sse_event['event']}\ndata: {json.dumps(sse_event['data'])}\n\n")
                                replay_count += 1
                                
                                # Send batch when full
                                if len(batch) >= batch_size:
                                    yield "".join(batch)
                                    batch = []
                                
                                # Send heartbeat periodically during replay
                                if replay_count % 100 == 0 and heartbeat_handler.should_send_heartbeat():
                                    if batch:  # Flush pending batch first
                                        yield "".join(batch)
                                        batch = []
                                    yield heartbeat_handler.get_heartbeat_sse()
                            
                            except Exception as e:
                                logger.error(f"❌ Error processing event {event_id}: {e}")
                                continue
                        
                        # Flush remaining batch
                        if batch:
                            yield "".join(batch)
                        
                        logger.info(f"✅ Replayed ALL {replay_count} events for session {project_uid}")
                    else:
                        logger.info(f"ℹ️ No events to replay for session {project_uid}")
                else:
                    logger.info(f"ℹ️ Stream is empty, skipping replay")
            else:
                logger.info(f"🆕 New generation - skipping replay, will stream live events only")
            
            # Phase B: Subscribe to Pub/Sub for real-time events
            logger.info(f"📡 Subscribing to live events for session {project_uid}")
            
            pubsub = redis.pubsub()
            await pubsub.subscribe(f"events:{project_uid}")
            
            try:
                while True:
                    # Non-blocking check for messages with short 500ms timeout for responsive event delivery
                    message = await asyncio.wait_for(
                        pubsub.get_message(ignore_subscribe_messages=True),
                        timeout=0.5  # Short 500ms timeout for responsive event delivery
                    )
                    
                    if message and message["type"] == "message":
                        event_data = json.loads(message["data"])
                        
                        # Extract event ID from Pub/Sub message
                        event_id = event_data.get("id", "0-0")
                        event_type = event_data.get("type", "unknown")
                        event_payload = event_data.get("data", {})
                        
                        # SSE format with ID
                        yield f"id: {event_id}\n"
                        yield f"event: {event_type}\n"
                        yield f"data: {json.dumps(event_payload)}\n\n"
                        
                        # Check for terminal events
                        if event_type in ["complete", "error", "stopped"]:
                            logger.info(f"🏁 Terminal event received for session {project_uid}: {event_type}")
                            break
                    
                    # Send heartbeat if no message received
                    if heartbeat_handler.should_send_heartbeat():
                        yield heartbeat_handler.get_heartbeat_sse()
            
            finally:
                await pubsub.unsubscribe(f"events:{project_uid}")
                await pubsub.close()
                logger.info(f"🔌 Unsubscribed from session {project_uid}")
        
        except asyncio.TimeoutError:
            # Timeout waiting for Pub/Sub message - send heartbeat and continue
            pass
        except Exception as e:
            logger.error(f"❌ Error streaming from Redis for session {project_uid}: {e}", exc_info=True)
            error_event = {
                "event": "error",
                "data": {"message": f"Streaming error: {str(e)}", "error": True}
            }
            yield f"data: {json.dumps(error_event)}\n\n"
    
    @staticmethod
    async def generate_sse_events(
        prompt: str, 
        user_id: int, 
        model: str = "claude", 
        project_uid: str = None,
        project: Project = None,
        ischat: bool = False,
        selected_element: dict = None,
        workspace_id: int = None,
        db = None,
        files = None,
        errors = None  # dict: {"message": str, "retry_count": int}
    ) -> AsyncGenerator[str, None]:
        """Generic streaming with LangChain memory integration and file context"""
                
        # Track session and do simple cleanup
        if project_uid:
            StreamingService._track_session(project_uid)
            StreamingService._simple_cleanup()
        
        queue = asyncio.Queue()
        parser = StreamingContentParser(workspace_id=workspace_id, user_id=user_id, project_uid=project_uid, project=project, db=db)
        ai_response_content = ""  # Track full AI response for memory storage
        chat_mode_content = ""  # Track chat mode content for JSON
        screenshot_service = ScreenshotService()  # Initialize screenshot service
        files_context = ""  # Load files context
        logger.info(f"Stream: User ID {user_id} | Model: {model} | Project: {project_uid} | Chat: {ischat} | len(files): {len(files)}")

        # Load or create context memory - properly initialize with memory key
        if project_uid:
            memory_key = memory_service._sanitize_memory_key(project_uid)
            langchain_memory = memory_service._get_or_create_langchain_memory(memory_key)
            logger.info(f"✅ Memory initialized for project {project_uid} with {len(langchain_memory.chat_memory.messages)} existing messages")
        else:
            logger.warning("⚠️ No project_uid provided for memory initialization")

        if len(files) > 0:
            project_service = ProjectService(db)
            project = project_service.get_project_by_uuid_and_user_id(project_uid,user_id)

            # Get file records using project_id and file_ids
            file_records = FileUpload.get_files_by_project_and_file_ids(db, project.id, files)
            logger.info(f"Loading {len(file_records)} uploaded files for project {project_uid}")

            # Validation: Check file content sizes (1MB max per file)
            for file_record in file_records:
                is_valid, error_message = FileUploadUtils.validate_file_size(file_record, MAX_UPLOADED_FILE_SIZE_BYTES)
                
                if not is_valid:
                    error_event = {
                        "event": "error",
                        "data": {
                            "message_id": "file_validation_error",
                            "content": error_message,
                            "is_done": True,
                            "error": True,
                            "ischat": ischat,
                            "project_uid": project_uid
                        }
                    }
                    yield f"data: {json.dumps(error_event)}\n\n"
                    return
                    
            logger.info(f"File size validation passed for {len(file_records)} files")

            if file_records:
                files_context = "UPLOADED FILES CONTEXT:\n\n"
                for file_record in file_records:
                    # Determine file location and usage based on permission and file type
                    if file_record.permission:
                        # Check if it's an image (Cloudinary) or PDF/text (local client/public)
                        if file_record.url and file_record.url.startswith("https://res.cloudinary.com"):
                            # Public images via Cloudinary
                            logger.debug(f"File {file_record.original_filename} is a Cloudinary image")
                            location_info = f"PUBLIC IMAGE - Available via Cloudinary\n Cloudinary URL: {file_record.url}\n USAGE: Use this URL for displaying images in the app"
                        else:
                            # Public PDFs/text files in client/public folder - accessible via local path
                            local_path = f"/{file_record.original_filename}"
                            location_info = f"PUBLIC FILE - Available locally\n Local path: {local_path}\n USAGE: Use this path for downloads, links, or access in the app"
                            logger.debug(f"File {file_record.original_filename} is a public file in client/public")
                    else:
                        # Private file - for context only, not accessible
                        location_info = f"PRIVATE FILE - For context only (not accessible to users)\n USAGE: Use the content below for understanding/context, but don't create download links or display paths"
                    
                    files_context += f"--- FILE: {file_record.original_filename} ---\n"
                    files_context += f"{location_info}\n"
                    
                    # Add file content - especially important for private files (context only)
                    if file_record.text and file_record.text.strip():
                        files_context += f"📝 CONTENT:\n{file_record.text}\n\n"
                    else:
                        # For private files, always mention content availability
                        if not file_record.permission:
                            files_context += f"📝 CONTENT: No text content extracted (image or binary file)\n\n"
                        else:
                            files_context += f"📝 CONTENT: No text content available\n\n"
                
                logger.info(f"📄 Loaded {len(file_records)} uploaded files for project {project_uid}")
                # add files context to memory as FILES phase
                logger.info(f"prompt from the user: {prompt}   | files_context: {files_context}")
                memory_service.add_conversation_turn(
                                            user_message=prompt,
                                            ai_response=files_context,
                                            project_uid=project_uid,
                                            project_id=project.id,
                                            user_id=user_id,
                                            workspace_id=workspace_id,
                                            phase=MemoryPhase.FILES
                                        )
                logger.info(f"💾 Added FILES context for {project_uid} - uploaded files auto-saved")
            else:
                logger.warning(f"⚠️ No file records found for project {project.id} with file IDs: {files}") 
        # Initialize the deployer with error handling
        try:
            deployer = ReactNodeDeployer()
            verceldeployer = VercelDeployer(token=settings.vercel_token, team_id=settings.vercel_team_id)
            logger.info("Deployment manager initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize deployer: {e}")
            raise e
            deployer = None
        
        try:
            # Get conversation context using optimized phase-based logic
            context = ""
            if project_uid:
                try:                   
                    # Fast single check: WEB phase first
                    web_context = memory_service.get_phase_memory(project_uid, MemoryPhase.WEB)
                    chat_context = memory_service.get_phase_memory(project_uid, MemoryPhase.CHAT)

                    if web_context.strip() or chat_context.strip():
                        # WEB or CHAT exists - combine them (fastest path)
                        context_parts = []
                        if web_context.strip():
                            context_parts.append(f"[WEB CONTEXT]\n{web_context}")
                        if chat_context.strip():
                            context_parts.append(f"[CHAT CONTEXT]\n{chat_context}")
                        
                        context = "\n\n".join(context_parts)
                        logger.info(f"🌐 Using WEB and CHAT context for {project_uid}")
                    else:
                        # Neither WEB nor CHAT exists - get all phases at once
                        context = memory_service.get_all_phases_memory(project_uid)
                        logger.info(f"🔄 Using all phases for {project_uid}")

                except Exception as e:
                    # Fast fail - no elaborate fallbacks
                    logger.warning(f"Phase context failed for {project_uid}: {e}")
                    context = ""
            else:
                logger.warning(f"⚠️ No project_uid provided")

            # Manipulate the Prompt by Apply EFFICIENT CATCHING if selected element provided
            selected_element_prompt = None
            if selected_element is not None:
                element_info = InspectorPrompt.get_element_targeting_prompt(selected_element)
                selected_element_prompt = prompt
                prompt = f"{prompt}\n{element_info}"
            # Get existing project files if project exists (for updates)
            existing_files_context = ""
            if project_uid and not ischat:
                existing_files_context = await StreamingService._get_existing_project_files(project_uid)
                if existing_files_context:
                    logger.info(f"📂 Retrieved existing project files for {project_uid}")
                else:
                    logger.info(f"📂 No existing files found for project {project_uid} (new project)")
            
            # Choose prompt based on chat mode with context
            if ischat:
                # Use discussion prompt for chat mode - no implementation, just guidance
                # Include files context in chat mode as well
                combined_context = context
                if files_context:
                    combined_context = f"{context}\n\n{files_context}" if context else files_context
                
                full_prompt = DiscussionPrompts.get_discussion_prompt(prompt, context=combined_context)
                logger.info(f"🗣️ Using discussion mode for session {project_uid} - no file generation")
            else:
                # Use implementation prompt with context from previous conversations, existing files, AND uploaded files
                combined_context = context
                if existing_files_context:
                    combined_context = f"{context}\n\n{existing_files_context}" if context else existing_files_context
                if files_context:
                    combined_context = f"{combined_context}\n\n{files_context}" if combined_context else files_context
                
                # Add user-reported errors to context if provided
                if errors and isinstance(errors, dict):
                    error_message = errors.get("message", "").strip()
                    retry_count = errors.get("retry_count", 0)
                    
                    # Validate retry count (max 3 retries)
                    if retry_count > 3:
                        logger.warning(f"⚠️ Retry count {retry_count} exceeds maximum of 3 for project {project_uid}")
                        error_event = {
                            "event": "max_retries_exceeded",
                            "data": {
                                "project_uid": project_uid,
                                "error": "Maximum retry attempts (3) exceeded",
                                "retry_count": retry_count,
                                "is_done": True
                            }
                        }
                        yield f"data: {json.dumps(error_event)}\n\n"
                        return
                    
                    if error_message:
                        retry_info = f" (Retry {retry_count}/3)" if retry_count > 0 else ""
                        error_section = f"IMMEDIATE ISSUES TO RESOLVE{retry_info}:\n{error_message}\nAND UPDATE REQUIRED FILES ONLY"
                        
                        if combined_context:
                            combined_context = f"{combined_context}\n\n{error_section}"
                        else:
                            combined_context = error_section
                
                full_prompt = StaticPromptHandler.get_system_prompt(prompt, context=combined_context)
                logger.info(f"🚀 Using implementation mode for project {project_uid} with context, existing files, and uploaded files")
            
            logger.info(f"🚀 Starting generation for project {project_uid} | Chat: {ischat}")
            
            # Initialize heartbeat handler
            heartbeat_handler = HeartbeatHandler(interval=SSE_HEARTBEAT_INTERVAL)
            
            # Send initial connection heartbeat
            yield heartbeat_handler.get_heartbeat_sse()
            
            # Initialize LLM with streaming using model manager
            if model.lower() == "claude":
                model_manager = ModelManager()
                claude_provider = model_manager.providers['claude']
                
                if not claude_provider.is_available():
                    raise ValueError("Claude model is not available or configured")
                
                # Get the base model and configure for streaming
                llm = claude_provider.model
                llm.streaming = True
                llm.callbacks = [SSECallbackHandler(queue)]
            else:
                raise ValueError(f"Model {model} not supported")
            
            # Debug logging for development only (sanitized)
            logger.info(f"📝 Prompt - {full_prompt} chars for project {project_uid}")

            # Start generation
            generation_task = asyncio.create_task(
                llm.ainvoke([HumanMessage(content=full_prompt)])
            )
            project_path = None
            
            # Generic streaming loop
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=1.5)
                    
                    if event["type"] == "token":
                        logger.debug(f"🔹 Token: Event")
                        # Accumulate AI response content for memory (for both chat and implementation modes)
                        ai_response_content += event["content"]
                        
                        # Send heartbeat during active streaming if needed
                        if heartbeat_handler.should_send_heartbeat():
                            yield heartbeat_handler.get_heartbeat_sse()
                        
                        # In chat mode, skip artifact parsing since we don't want file generation
                        if ischat:
                            # Accumulate chat content for JSON storage
                            chat_mode_content += event["content"]
                            # Simple text streaming for chat mode - no artifact processing
                            yield f"data: {json.dumps({'event': 'text', 'data': {'content': event['content']}})}\n\n"
                        else:
                            # Process each token and stream updates for implementation mode
                            parser_events = parser.process_token(event["content"])
                            
                            # Stream all events in SSE format
                            for parser_event in parser_events:
                                yield f"data: {json.dumps(parser_event)}\n\n"
                    
                    elif event["type"] == "done":
                        # Save conversation to appropriate phase based on mode
                        logger.info("✅ Generation done - finalizing")
                        
                        # Mark ai_generation as COMPLETED immediately when done event is received
                        if not ischat and project_uid:
                            logger.info(f"📍 Checkpoint: ai_generation -> COMPLETED (in streaming service)")
                            try:
                                await SessionService.update_checkpoint(
                                    project_uid=project_uid,
                                    checkpoint_name="ai_generation",
                                    status=CheckpointStatus.COMPLETED,
                                    job_type="generation"
                                )
                            except Exception as checkpoint_err:
                                logger.error(f"❌ Failed to update ai_generation checkpoint: {checkpoint_err}")
                        
                        if project_uid and ai_response_content.strip():
                            try:
                                if ischat:
                                    # Save chat mode conversation to CHAT phase (accumulate)
                                    memory_service.add_conversation_turn(
                                        user_message=prompt,
                                        ai_response=ai_response_content,
                                        project_uid=project_uid,
                                        project_id=project.id,
                                        user_id=user_id,
                                        workspace_id=workspace_id,
                                        phase=MemoryPhase.CHAT
                                    )
                                    logger.info(f"💾 Added CHAT conversation for {project_uid} - context history auto-saved")
                                else:
                                    # Save implementation mode conversation to WEB phase (replace)
                                    if selected_element is not None:
                                        prompt = selected_element_prompt
                                    memory_service.replace_phase_memory(
                                        project_id=project.id,
                                        project_uid=project_uid,
                                        user_id=user_id,
                                        workspace_id=workspace_id,
                                        phase=MemoryPhase.WEB,
                                        user_message=prompt,
                                        ai_response=ai_response_content
                                    )
                                    logger.info(f"💾 Saved/Replaced WEB phase for {project_uid} - context history auto-saved")
                                
                                # Update session tracking after successful save
                                StreamingService._track_session(project_uid)
                                
                            except Exception as e:
                                logger.error(f"Failed to save conversation to phase: {e}")
                        elif not project_uid:
                            logger.warning(f"⚠️ No project_uid provided for phase save (chat: {ischat})")

                        if ischat:
                            # Chat mode - no file generation, just send completion
                            logger.info("✅ Chat consultation complete - no files generated")
                            final_completion_event = {
                                "event": "completion",
                                "data": {
                                    "message": "Chat consultation completed",
                                    "ischat": True,
                                    "project_uid": project_uid,
                                    "files_saved": 0
                                }
                            }
                        else:
                            logger.info("✅ Generation complete - get_final_result")
                            # Implementation mode - generate and save files
                            final_result = parser.get_final_result()
                            
                            # Save artifact files to project folder (not streamed)
                            files_saved = 0
                            if final_result['artifact'] and project_uid:
                                logger.info(f"💾 Saving Artifacts for {project_uid} {len(final_result['artifact'])} files")
                                project_path, saved_files = await StreamingService._save_artifact_files(final_result['artifact'], project_uid)
                                logger.info(f"💾 Saved artifacts to {project_path}")
                                files_saved = len(final_result['artifact'])
                                
                                # Mark file_saved as COMPLETED after files are actually saved
                                logger.info(f"📍 Checkpoint: file_saved -> COMPLETED (in streaming service)")
                                try:
                                    await SessionService.update_checkpoint(
                                        project_uid=project_uid,
                                        checkpoint_name="file_saved",
                                        status=CheckpointStatus.COMPLETED,
                                        message=f"Saved {files_saved} files",
                                        job_type="generation"
                                    )
                                except Exception as checkpoint_err:
                                    logger.error(f"❌ Failed to update file_saved checkpoint: {checkpoint_err}")
                            else:   
                                logger.error(f"No artifacts to save for {project_uid}")
                            # Send final completion event
                            final_completion_event = parser.get_completion_event(project_uid, files_saved)
                            final_completion_event["data"]["ischat"] = False
                        
                        yield f"data: {json.dumps(final_completion_event)}\n\n"
                        
                        # Trigger Git operations synchronously AFTER yielding completion event
                        # Worker receives completion event immediately (correct timestamp)
                        # Generator continues with Git operations (won't block worker)
                        if not ischat and project_path and project_uid and saved_files:
                            logger.info(f"🔄 Starting Git operations for {project_uid}")
                            try:
                                base_dir = Path(STATIC_FILES_PATH) / project_uid
                                copy_inspector_js(project_path)
                                # Run Git operations synchronously (not background)
                                # This ensures Git is ready before Vercel deployment in finally block
                                await StreamingService._git_integration_async(project_uid, base_dir, saved_files)
                                logger.info(f"✅ Git operations completed for {project_uid}")
                            except Exception as git_err:
                                logger.error(f"❌ Git operations failed for {project_uid}: {git_err}", exc_info=True)
                        
                        break
                    
                    elif event["type"] == "error":
                        logger.error(f"❌ Generation error: {event}")
                        error_event = {
                            "event": "error",
                            "data": {
                                "message_id": getattr(parser, 'message_id', 'unknown'),
                                "content": f"Error: {event['content']}",
                                "is_done": True,
                                "error": True,
                                "ischat": ischat,
                                "project_uid": project_uid
                            }
                        }
                        yield f"data: {json.dumps(error_event)}\n\n"
                        break
                        
                except asyncio.TimeoutError as e:
                    # Send heartbeat during idle periods to keep connection alive
                    if heartbeat_handler.should_send_heartbeat():
                        yield heartbeat_handler.get_heartbeat_sse()
                    
                    # Check if generation task is complete
                    if generation_task.done():
                        logger.info("✅ Generation task completed BREAKING")
                        result = generation_task.result()
                        print("Task finished despite timeout:", result)
                        break
                    continue
            
            await generation_task
            logger.info("✅ Generation task fully awaited, generator finishing")
            
            # Return project_path and saved_files for Git operations (to be done by worker)
            # Do NOT do Git operations here - let the generator finish cleanly
            # Worker will handle Git operations after consuming all events

        except Exception as e:
            logger.error(f"💥 Stream generation failed: {e}")
            error_event = {
                "event": "error",
                "data": {
                    "message_id": getattr(parser, 'message_id', 'unknown'),
                    "content": f"Generation failed: {str(e)}",
                    "is_done": True,
                    "error": True,
                    "ischat": ischat,
                    "project_uid": project_uid
                }
            }
            yield f"data: {json.dumps(error_event)}\n\n"
        
        finally:
            # Save chat history before cleanup with user prompt
            parser.user_prompt = prompt  # Pass the user prompt to parser
            parser.chat_mode_content = chat_mode_content if ischat else ""  # Pass chat content for chat mode
            parser.finalize_chat_history()
            
            logger.info("🔚 Stream generation finished")
            
            # Skip all deployment/preview logic in chat mode
            if ischat:
                try:
                    logger.info(f"🧹 Clearing LangChain memory after successful deployment for {project_uid}")
                    memory_service.clear_conversation(project_uid=project_uid)
                    logger.info(f"✅ LangChain memory cleared successfully for {project_uid}")
                except Exception as e:
                    logger.error(f"❌ Failed to clear LangChain memory for {project_uid}: {e}")
                # Send final done event for chat mode
                final_done_event = {
                    "event": "done",
                    "data": {
                        "message": "Chat consultation completed",
                        "is_done": True,
                        "ischat": True,
                        "project_uid": project_uid
                    }
                }
                yield f"data: {json.dumps(final_done_event)}\n\n"
                return  # Exit early, skip all deployment logic
            
            # Only proceed with preview/deployment if we have a valid project path (i.e., files were generated)
            if project_path:
                logger.info(f"🚀 Preview process started for project {project_uid} {project_path}")
            else:
                logger.info(f"⚠️ No project path available for {project_uid} - skipping preview/deployment (no artifacts generated)")

            result = None  # Initialize result variable
            app_url = None  # Initialize app_url variable

            if project_path:
                # Show preview event before deployment starts
                yield f"data: {json.dumps(parser.get_preview_event(project_uid, files_saved))}\n\n"

                # Save final done event with project path
                logger.info(f"Deploying project {project_uid} from {project_path}")

                vercel_result = verceldeployer.deploy(
                            project_name=f"{GITHUB_REPO_PREFIX}{project_uid}",
                            repo_path=project_path,
                            target="preview",  # Use the custom or standard target
                            framework="nextjs",
                            root_directory="client",
                            wait_for_completion=True
                        )
                # TOD deploy backend when available to FLY
                    # result = deployer.deploy(
                    #         project_path=project_path,
                    #         app_name=project_uid,
                    #         environment='preview'
                    #     )
                    #FLY CONFIG
                    # if result and result['success']:
                    #     logger.info(f"✅ Deployment successful for {project_uid}")
                    #     app_url = copy.deepcopy(result['urls']['app_url'])

                logger.info(f"Deployment result React FE for {project_uid}: {vercel_result}")
                if vercel_result and vercel_result['status'] == 'READY':
                    logger.info(f"✅ Deployment successful for {project_uid}")
                    app_url = copy.deepcopy(vercel_result['final_url'])
                    domains = vercel_result.get('domains', [])
                    yield f"data: {json.dumps({'event': 'preview_success', 'data': {'project_uid': project_uid, 'content':app_url }})}\n\n"
                    logger.info(f"✅ Preview URL for {project_uid}: {app_url}")

                    # Clear LangChain memory after successful deployment
                    try:
                        logger.info(f"🧹 Clearing LangChain memory after successful deployment for {project_uid}")
                        memory_service.clear_conversation(project_uid=project_uid)
                        logger.info(f"✅ LangChain memory cleared successfully for {project_uid}")
                    except Exception as e:
                        logger.error(f"❌ Failed to clear LangChain memory for {project_uid}: {e}")

                    # Take screenshot silently in background (non-blocking)
                    try:
                        # app_url = copy.deepcopy(result['urls']['app_url'])
                        asyncio.create_task(StreamingService._take_screenshot_async(screenshot_service, app_url, project_uid))
                    except Exception as e:
                        logger.error(f"Failed to start background screenshot task for {project_uid}: {e}")

                else:
                    logger.error(f"❌ Vercel deployment failed for {project_uid}: {vercel_result}")
                    
                    # Use build errors that are already included in vercel_result by wait_for_deployment
                    error_logs = vercel_result.get("build_errors") if vercel_result else None
                    
                    # If no build errors in vercel_result, create a basic error message
                    if not error_logs:
                        status = vercel_result.get('status', 'UNKNOWN') if vercel_result else 'NO_RESULT'
                        error_logs = f"Final deployment status: {status}"
                    
                    # Send detailed failure event with actual build errors
                    failure_event = {
                        "event": "deployment_failed", 
                        "data": {
                            "error_logs": error_logs
                        }
                    }
                    yield f"data: {json.dumps(failure_event)}\n\n"
            else:
                logger.error(f"❌ Deployment failed: No project Path for {project_uid}")
                
                # Send generic failure event for missing project path
                failure_event = {
                    "event": "deployment_failed",
                    "data": {
                        "error_logs": "deployment_failed - no error logs available"
                    }
                }
                yield f"data: {json.dumps(failure_event)}\n\n"

            # Update the project table with preview URL if deployment successful
            if project_uid and project_path and app_url:
                try:
                    logger.info(f"Updating project {project_uid} with preview URL with {user_id}")
                    
                    project_service = ProjectService(db)
                    project = project_service.get_project_by_uuid_and_user_id(project_uid,user_id)
                    if project is None:
                        raise ValueError(f"Project with UID {project_uid} not found for user {user_id}")
                    
                    # Update preview URL and deployment status
                    deployment = db.query(Deployment).filter(Deployment.project_id == project.id).first()
                    if vercel_result and vercel_result['status'] == 'READY':
                        project.preview_url = app_url
                        if deployment:
                            deployment.status = DeploymentStatus.DEPLOYED
                            deployment.deployed_url = app_url
                        logger.info(f"✅ Updated project {project_uid} with preview URL: {app_url}")
                    else:
                        if deployment:
                            deployment.status = DeploymentStatus.FAILED
                            
                    logger.info(f"✅ Updated project {project_uid} with preview URL: {app_url}")
                    db.commit()

                except Exception as e:
                    logger.error(f"Failed to update project for preview URL update: {e}")
                    try:
                        db.rollback()
                    except:
                        pass

                finally:
                    db.close()
            else:
                logger.info(f"Skipping project update - no valid project_path ")
                error_event = {
                "event": "error2",
                "data": {
                    "message_id": getattr(parser, 'message_id', 'unknown'),
                    "content": f"Generation failed:",
                    "is_done": True,
                    "error": True,
                    "ischat": ischat,
                    "project_uid": project_uid
                            }
                        }
                yield f"data: {json.dumps(error_event)}\n\n"
                                        
            final_done_event = {
                "event": "done",
                "data": {
                    "message": "Stream completed",
                    "is_done": True,
                    "ischat": ischat,
                    "project_uid": project_uid
                }
            }
            logger.info("🔚 Final done event sent")
            yield f"data: {json.dumps(final_done_event)}\n\n"
    
    @staticmethod
    async def _take_screenshot_async(screenshot_service: ScreenshotService, app_url: str, project_uid: str = None):
        """Take screenshot in background without blocking the main flow and save Base64 to database"""
        try:
            logger.info(f"📸 Starting background screenshot process for project {project_uid}: {app_url}")
            
            # Run screenshot capture and database save using asyncio.to_thread for better async handling
            screenshot_result = await asyncio.to_thread(
                screenshot_service.take_website_screenshot_and_save_to_db, 
                app_url, 
                project_uid
            )
            
            if screenshot_result.get('success'):
                logger.info(f"✅ Screenshot process completed for project {project_uid}")
            else:
                logger.error(f"❌ Screenshot failed for project {project_uid}: {screenshot_result.get('error', 'Unknown error')}")
                
        except Exception as e:
            logger.error(f"❌ Background screenshot process failed for project {project_uid}: {e}")
    
    @staticmethod
    async def _save_artifact_files(files: dict, project_uid: str):
        """Save fullstack application files with proper directory structure"""
        try:
            base_dir = Path(STATIC_FILES_PATH) / project_uid
            base_dir.mkdir(parents=True, exist_ok=True)

            files_dir_public = base_dir / "files" / "public" / "images"
            files_dir_public.mkdir(parents=True, exist_ok=True)

            files_dir_private = base_dir / "files" / "private" / "images"
            files_dir_private.mkdir(parents=True, exist_ok=True)

            if base_dir is None or not base_dir.exists():
                logger.error(f"Invalid base directory for saving files: {base_dir}")
            
            saved_files = []
            
            logger.info(f"💾 Saving {len(files)} files for project {project_uid}")
            
            for relative_path, content in files.items():
                if not content or not relative_path:
                    logger.warning(f"Skipping empty file: {relative_path}")
                    continue
                    
                # Create full file path
                file_path = base_dir / relative_path
                
                # Create parent directories
                file_path.parent.mkdir(parents=True, exist_ok=True)
                
                # Write file content
                file_path.write_text(content, encoding="utf-8")
                saved_files.append(relative_path)
                logger.info(f"✅ Saved: {relative_path}")
            
            if saved_files:
                # Create a simple manifest
                manifest = {
                    "project_uid": project_uid,
                    "type": "fullstack",
                    "files": saved_files,
                    "structure": {
                        "client": [f for f in saved_files if f.startswith('client/')],
                        "server": [f for f in saved_files if f.startswith('server/')],
                        "root": [f for f in saved_files if '/' not in f]
                    },
                    "file_count": len(saved_files)
                }
                
                manifest_path = base_dir / "project.json"
                manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
                
                logger.info(f"🎉 Project created: {base_dir}")
                
            else:
                logger.error(f"❌ No files saved for project {project_uid}")
                logger.warning("No files were saved")
            
            if base_dir is None or not base_dir.exists():
                logger.error(f"Invalid base directory after saving files: {base_dir}")
            return base_dir , saved_files
        except Exception as e:
            logger.error(f"Failed to save files: {e}")
            raise e

    @staticmethod
    async def _git_integration_async(project_uid: str, project_path: Path, saved_files: List[str]):
        """Non-blocking Git integration for project version control"""
        try:
            logger.info(f"🚀 Git integration started for project {project_uid}")
            
            # Publish git_commit PROCESSING checkpoint
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.PROCESSING,
                message="Committing code to Git...",
                job_type="generation"
            )
            
            # Initialize repository if needed
            init_result = await git_service.init_project_repo_async(project_uid, project_path)
            
            if not init_result['success']:
                logger.warning(f"⚠️ Git init failed for {project_uid}: {init_result.get('error')}")
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name="git_commit",
                    status=CheckpointStatus.FAILED,
                    message=f"Git init failed: {init_result.get('error')}",
                    job_type="generation"
                )
                return
            
            # Commit changes
            commit_result = await git_service.commit_and_push_async(
                project_uid, 
                saved_files, 
                f"VibeBuilder auto-save: {len(saved_files)} files updated"
            )
            
            if commit_result['success']:
                commit_hash = commit_result.get('commit_hash', 'unknown')
                logger.info(f"✅ Git commit successful for {project_uid}: {commit_hash[:8] if commit_hash else 'no-changes'}")
                
                # Mark git_commit as COMPLETED
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name="git_commit",
                    status=CheckpointStatus.COMPLETED,
                    message=f"Committed: {commit_hash[:8] if commit_hash else 'no-changes'}",
                    job_type="generation"
                )
                
                # GitHub integration (non-blocking background)
                logger.info(f"🌐 Starting GitHub integration for {project_uid}")
                
                await StreamingService._github_integration_async(project_uid, project_path, saved_files)
                
            else:
                logger.error(f"❌ Git commit failed for {project_uid}: {commit_result.get('error')}")
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name="git_commit",
                    status=CheckpointStatus.FAILED,
                    message=f"Commit failed: {commit_result.get('error')}",
                    job_type="generation"
                )
                
        except Exception as e:
            logger.error(f"❌ Git integration error for {project_uid}: {e}")
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="git_commit",
                status=CheckpointStatus.FAILED,
                message=f"Git error: {str(e)}",
                job_type="generation"
            )

    @staticmethod
    async def _github_integration_async(project_uid: str, project_path: Path, saved_files: List[str]):
        """Non-blocking GitHub integration (runs after Git commit)"""
        try:
            logger.info(f"🌐 GitHub integration started for project {project_uid}")
            
            # Publish deployment PROCESSING checkpoint
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="deployment",
                status=CheckpointStatus.PROCESSING,
                message="Deploying to GitHub...",
                job_type="generation"
            )
            
            # Create GitHub repo and push
            github_result = await git_service.create_github_repo_and_push_async(
                project_uid, 
                project_path,
                f"VibeBuilder project: {project_uid} - {len(saved_files)} files"
            )
            
            if github_result['success']:
                logger.info(f"✅ GitHub integration successful for {project_uid}: {github_result['repo_url']}")
                
                # Mark deployment as COMPLETED
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name="deployment",
                    status=CheckpointStatus.COMPLETED,
                    message=f"Deployed: {github_result.get('repo_url', 'success')}",
                    job_type="generation"
                )
                
                # Trigger database setup after successful GitHub repo creation
                ##asyncio.create_task(project_database_service.setup_after_github_creation(project_uid))
            else:
                logger.warning(f"⚠️ GitHub integration failed for {project_uid}: {github_result.get('error')}")
                await SessionService.update_checkpoint(
                    project_uid=project_uid,
                    checkpoint_name="deployment",
                    status=CheckpointStatus.FAILED,
                    message=f"Deployment failed: {github_result.get('error')}",
                    job_type="generation"
                )
                
        except Exception as e:
            logger.error(f"❌ GitHub integration error for {project_uid}: {e}")
            await SessionService.update_checkpoint(
                project_uid=project_uid,
                checkpoint_name="deployment",
                status=CheckpointStatus.FAILED,
                message=f"Deployment error: {str(e)}",
                job_type="generation"
            )


    @staticmethod
    async def get_conversation_history(memory_key: str, project_uid: str = None) -> dict:
        """Get conversation history from LangChain memory"""
        if memory_key:
            StreamingService._track_session(project_uid)
        return memory_service.get_conversation_history(memory_key, project_uid)
    
    @staticmethod
    async def clear_session_memory(project_uid: str = None) -> dict:
        """Clear LangChain conversation memory for a session"""
        try:
            memory_service.clear_conversation(project_uid)

            # Remove from session tracking (thread-safe)
            session_key = f"project_uid"
            with StreamingService._session_lock:
                StreamingService._session_access.pop(session_key, None)
            
            return {"success": True, "message": "LangChain session memory cleared successfully"}
        except Exception as e:
            logger.error(f"Failed to clear LangChain session memory: {e}")
            return {"error": str(e)}
    
    @staticmethod
    async def get_memory_stats() -> dict:
        """Get LangChain memory statistics"""
        basic_stats = memory_service.get_memory_stats()
        with StreamingService._session_lock:
            basic_stats["active_session_tracking"] = len(StreamingService._session_access)
        return basic_stats
    
    @staticmethod
    async def _get_existing_project_files(project_uid: str) -> str:
        """Get existing project files to provide context for updates"""
        try:
            project_path = Path(STATIC_FILES_PATH) / project_uid
            
            if not project_path.exists():
                return ""
            
            files_context = "EXISTING PROJECT FILES (for reference and updates):\n\n"
            files_folder = "files"
    
            # Get all files recursively
            for file_path in project_path.rglob("*"):
                if file_path.is_file() and not file_path.name.startswith('.'):
                    relative_path = file_path.relative_to(project_path)
                    
                    # Skip all files in the 'files' directory completely
                    if relative_path.parts[0] == files_folder:
                        continue
                        
                    logger.info(f"Processing file: {relative_path}")
                    try:
                        # Read text files only (excluding binaries and large files)
                        if file_path.suffix in ALLOWED_FILE_EXTENSIONS:
                            # Skip large files
                            if file_path.stat().st_size > MAX_FILE_SIZE_BYTES:
                                files_context += f"--- {relative_path} ---\n[Large file - content skipped]\n\n"
                                continue
                                
                            with open(file_path, 'r', encoding='utf-8') as f:
                                content = f.read()
                            files_context += f"--- {relative_path} ---\n{content}\n\n"
                        else:
                            files_context += f"--- {relative_path} ---\n[Binary file]\n\n"
                            
                    except Exception as e:
                        logger.warning(f"Could not read file {file_path}: {e}")
            
            logger.info(f"Loaded existing files context for project {project_uid}")
            return files_context
            
        except Exception as e:
            logger.error(f"Error getting existing files for project {project_uid}: {e}")
            return ""
