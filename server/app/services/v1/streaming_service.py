import asyncio
import json
import logging
import threading
import uuid
from pathlib import Path
from typing import AsyncGenerator, List
import time
import copy
import httpx
from app.core.constants import GITHUB_REPO_PREFIX
from app.core.redis_client import redis_client
from app.core.redis_handlers import StreamHandler, HeartbeatHandler


from app.utils.model_manager import ModelManager
from app.utils.file_upload import FileUploadUtils
from app.services.v1.ai_log_service import log_ai_api_call
#deployment imports
from deployment.deploy import ReactNodeDeployer
from deployment.vcl.robust_vercel_deployer import VercelDeployer
from deployment.fly.fly_backend_deployer import FlyBackendDeployer

#import prompts
from app.prompts.v1.discussion_prompt import DiscussionPrompts
from app.prompts.v1.website_generation import SystemPrompts
from app.prompts.v1.inspector_prompt import InspectorPrompt
from app.prompts.v1.generic_generation_prompt import get_generic_generation_prompt
from app.prompts.v1.fullstack_website_generation import StaticPromptHandler
from app.prompts.v1.project_summary import get_project_summary_prompt
from app.models.database import get_db

# import service
from app.services.v1.session_service import SessionService
from .memory_service import memory_service
from .stream_parser_service import StreamingContentParser
from .memory_service import MemoryPhase
from .screenshot_service import ScreenshotService
from .git_service import git_service
from app.services.v1.project_service import ProjectService
from .streaming_operations import streaming_operations
from app.utils.retry_helper import execute_checkpoint_with_retry
from .third_party_detection_service import third_party_detection_service
from app.schemas.v1.third_party import ThirdPartyDetectionResult
from .supabase_db_service import SupabaseDBService
from .supabase_project_pool_service import SupabaseProjectPoolService
from app.services.v1.github_service import github_service
#import models
from app.models.project import Project
from app.models.files_upload import FileUpload
from app.models.deployment import Deployment, DeploymentStatus
from app.schemas.v1.session import CheckpointStatus, SessionStatus
# Import database service
from app.services.v1.project_database_service import project_database_service

#
from deployment.code_utils import copy_template_files

# Initialize logger with proper configuration for trace-level logging
logger = logging.getLogger(__name__)
# Ensure logger captures all levels including DEBUG and custom TRACE
# The actual log level is controlled by root logger configuration in logging_config.py
# This ensures proper propagation and no level filtering at module level
logger.setLevel(logging.DEBUG)  # Set to DEBUG to capture all detailed logs
logger.propagate = True  # Ensure logs propagate to root logger handlers

# Import constants from shared module
from app.core.constants import (
    STATIC_FILES_PATH, 
    MAX_FILE_SIZE_BYTES, 
    ALLOWED_FILE_EXTENSIONS,
    EXCLUDED_DIRECTORIES,
    MAX_UPLOADED_FILE_SIZE_BYTES,
    SSE_HEARTBEAT_INTERVAL
)
from app.core.config import settings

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
            # Send immediate acknowledgment to client (no ID - this is before stream starts)
            ack_event = {
                "type": "connected",
                "data": {"message": "Stream connected", "project_uid": project_uid}
            }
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
            
            # Send status update (only if session exists) - no ID, this is initial metadata
            if session:
                status_event = {
                    "type": "status",
                    "data": {
                        "status": session.status.value,
                        "message": f"Generation {session.status.value}",
                        "progress": session.progress
                    }
                }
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
                
                # Use generation_ prefix for stream key
                stream_session_id = f"generation_{project_uid}"
                
                # Check if stream exists first
                try:
                    stream_info = await stream_handler.get_stream_info(stream_session_id)
                    total_events = stream_info.get('length', 0)
                    logger.info(f"📊 Redis Stream 'events:generation_{project_uid}' has {total_events} total events")
                except Exception as e:
                    logger.warning(f"⚠️ Stream 'events:generation_{project_uid}' doesn't exist yet or error getting info: {e}")
                    total_events = 0
                
                if total_events > 0:
                    # Read events from last_event_id (using same method as gencontext)
                    logger.info(f"🔍 Reading events AFTER '{last_event_id}' ({total_events} total events in stream)...")
                    # Redis XREAD returns events in INCREMENTAL ORDER (timestamp-based)
                    # Event IDs format: {millisecond_timestamp}-{sequence} (e.g., 1733693123456-0)
                    # Client should track the LAST event_id received to resume from that point
                    events = await stream_handler.read_events(
                        session_id=stream_session_id,
                        last_event_id=last_event_id,
                        count=5000
                    )
                    
                    logger.info(f"📦 Retrieved {len(events)} events from Redis Stream (in chronological order)")
                    
                    if events:
                        replay_count = 0
                        batch = []
                        batch_size = 10  # Send events in batches of 10 for faster delivery
                        last_event_type = None  # Track last event type to detect completion
                        
                        for event_id, event_data in events:
                            try:
                                event_type = event_data["type"]
                                last_event_type = event_type  # Track the last event
                                
                                sse_event = {
                                    "event": event_type,
                                    "data": event_data["data"]
                                }
                                
                                # CRITICAL: Include Redis stream ID for resume capability
                                # Format: id: {timestamp_ms}-{sequence}
                                # Client MUST track this to resume: EventSource(url, {lastEventId: "1733693123456-0"})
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
                                logger.error(f"❌ Error processing event {event_id}: {e}", exc_info=True)
                                continue
                        
                        # Flush remaining batch
                        if batch:
                            yield "".join(batch)
                        
                        logger.info(f"✅ Replayed ALL {replay_count} events for session {project_uid}")
                        
                        # Check if last event was terminal - if so, exit without subscribing to Pub/Sub
                        if last_event_type in ["complete"]:
                            logger.info(f"🏁 Terminal event '{last_event_type}' found in replay - stream complete, exiting")
                            return
                    else:
                        logger.info(f"ℹ️ No events to replay for session {project_uid}")
                else:
                    logger.info(f"ℹ️ Stream is empty, skipping replay")
            else:
                logger.info(f"🆕 New generation - skipping replay, will stream live events only")
            
            # Phase B: Subscribe to Pub/Sub for real-time events
            logger.info(f"📡 Subscribing to live events for session {project_uid}")
            
            pubsub = redis.pubsub()
            stream_session_id = f"generation_{project_uid}"
            await pubsub.subscribe(f"events:{stream_session_id}")
            
            try:
                while True:
                    # Send heartbeat to keep connection alive during worker processing
                    if heartbeat_handler.should_send_heartbeat():
                        yield heartbeat_handler.get_heartbeat_sse()
                    
                    # Non-blocking check for messages with short timeout for responsive event delivery
                    try:
                        message = await asyncio.wait_for(
                            pubsub.get_message(ignore_subscribe_messages=True),
                            timeout=0.5  # Short 500ms timeout for responsive event delivery
                        )
                    except asyncio.TimeoutError:
                        # No message - continue to next iteration for heartbeat check
                        continue
                    
                    if message and message["type"] == "message":
                        event_data = json.loads(message["data"])
                        
                        # Extract Redis stream ID from Pub/Sub message (added by worker)
                        # Redis ensures IDs are ALWAYS in INCREMENTAL ORDER: {timestamp_ms}-{sequence}
                        # Each new event has timestamp >= previous event's timestamp
                        event_id = event_data.get("id", "0-0")
                        event_type = event_data.get("type", "unknown")
                        event_payload = event_data.get("data", {})
                        
                        # SSE format with Redis stream ID for resume capability
                        # Client tracks this ID to resume: ?last_event_id={event_id}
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
                stream_session_id = f"generation_{project_uid}"
                await pubsub.unsubscribe(f"events:{stream_session_id}")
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
    async def handle_generic_message_validation(
        prompt: str,
        context: str,
        user_id: int,
        project_uid: str,
        project: Project,
        db,
        model_manager: ModelManager,
        parser: StreamingContentParser
    ) -> tuple[bool, AsyncGenerator[str, None]]:
        """
        Validate if message is generic (conversational) and handle complete response flow.
        
        Args:
            prompt: User's message
            context: Conversation context
            user_id: User ID
            project_uid: Project UID
            project: Project object
            db: Database session
            model_manager: Reusable ModelManager instance
            parser: StreamingContentParser instance
            
        Returns:
            Tuple of (is_generic: bool, generator: AsyncGenerator or None)
            - If generic: (True, generator that yields SSE events)
            - If implementation: (False, None)
        """
        logger.info("🔍 Running generic message validation...")
        try:
            # Prepare context summary for validation
            context_summary = "No previous context"
            if context:
                # Truncate context to reasonable length for validation
                context_summary = context[:500] + "..." if len(context) > 500 else context
            
            # Get validation prompt
            validation_prompt = get_generic_generation_prompt(
                user_prompt=prompt,
                context_summary=context_summary
            )
            
            # Call LLM for validation (non-streaming, reusing model_manager)
            # Run in thread to avoid blocking the async event loop (sync HTTP call)
            validation_response, validation_metadata = await asyncio.to_thread(
                model_manager.query_model_question,
                prompt=validation_prompt,
                model_type="openai"
            )
            
            logger.info(f"✅ Validation response received: {validation_response[:200]}...")
            
            # Parse JSON response
            try:
                validation_result = json.loads(validation_response.strip())
                classification = validation_result.get("classification", "IMPLEMENTATION")
                
                logger.info(f"📊 Classification: {classification} (confidence: {validation_result.get('confidence', 'N/A')})")
                
                # If GENERIC, return response immediately without code generation
                if classification == "GENERIC":
                    generic_response = validation_result.get("response", "Hello! I'm here to help you build websites. What would you like to create today?")
                    logger.info(f"💬 Generic message detected - returning conversational response")
                    
                    # Log the validation AI call
                    try:
                        db_session = db if db else next(get_db())
                        log_ai_api_call(
                            db=db_session,
                            user_id=user_id,
                            ai_provider=validation_metadata.get("provider", "openai"),
                            model=validation_metadata.get("model_name", "gpt-4o-mini"),
                            prompt_type="generic_message_validation",
                            execution_seconds=validation_metadata.get("execution_time", 0.0),
                            input_tokens=validation_metadata.get("input_tokens"),
                            output_tokens=validation_metadata.get("output_tokens"),
                            project_uid=project_uid
                        )
                    except Exception as log_error:
                        logger.warning(f"⚠️ Failed to log validation AI call: {log_error}")
                    
                    # Mark ai_generation checkpoint as COMPLETED for generic messages
                    if project_uid:
                        logger.info(f"📍 Checkpoint: ai_generation -> COMPLETED (generic message)")
                        try:
                            await SessionService.update_checkpoint(
                                project_uid=project_uid,
                                checkpoint_name="ai_generation",
                                status=CheckpointStatus.COMPLETED,
                                job_type="generation"
                            )
                        except Exception as checkpoint_err:
                            logger.error(f"❌ Failed to update ai_generation checkpoint: {checkpoint_err}", exc_info=True)
                    
                    # Mark session as completed for generic messages
                    if project_uid:
                        try:
                            await SessionService.update_status(
                                project_uid=project_uid,
                                status=SessionStatus.COMPLETED
                            )
                            logger.info(f"✅ Session {project_uid} marked as COMPLETED (generic message)")
                        except Exception as status_err:
                            logger.error(f"❌ Failed to update session status: {status_err}")
                    
                    # Create async generator for generic response
                    async def generate_generic_response():
                        """Generate SSE events for generic response"""
                        # Stream the generic response
                        message_id = f"msg_{str(uuid.uuid4()).replace('-', '')[:20]}"
                        
                        # Send completion event
                        completion_event = {
                            "event": "generic_completion",
                            "data": {
                                "message_id": message_id,
                                "message": "Generic response completed",
                                "response": generic_response,
                                "ischat": False,
                                "is_generic": True,
                                "project_uid": project_uid,
                                "files_saved": 0
                            }
                        }
                        yield f"data: {json.dumps(completion_event)}\n\n"
                        
                        # Add to chat history using parser method
                        if project_uid and project:
                            try:
                                # Use parser's finalize_chat_history to save in structured format
                                parser.user_prompt = prompt
                                parser.chat_mode_content = generic_response
                                parser.finalize_chat_history()
                                logger.info(f"💾 Generic conversation saved to chat history")
                            except Exception as mem_err:
                                logger.error(f"❌ Failed to save generic conversation: {mem_err}")
                        
                        # Send final done event to close the stream
                        done_event = {
                            "event": "done",
                            "data": {
                                "message": "Generic response completed",
                                "is_done": True,
                                "ischat": False,
                                "is_generic": True,
                                "project_uid": project_uid
                            }
                        }
                        yield f"data: {json.dumps(done_event)}\n\n"
                        
                        logger.info(f"✅ Generic message handling completed - stream closed for {project_uid}")
                    
                    return (True, generate_generic_response())
                
                else:
                    # IMPLEMENTATION - continue with normal processing
                    reason = validation_result.get("reason", "Requires code generation")
                    logger.info(f"🔨 Implementation required: {reason}")
                    return (False, None)
                    
            except json.JSONDecodeError as je:
                logger.warning(f"⚠️ Failed to parse validation JSON response: {je} - Continuing with implementation mode")
                return (False, None)
                
        except Exception as validation_error:
            logger.error(f"❌ Generic message validation failed: {validation_error} - Continuing with implementation mode", exc_info=True)
            return (False, None)
    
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
        is_generation_error = False  # Track if generation completed successfully
        final_result = None  # Initialize to avoid UnboundLocalError in finally block
        project_path = None  # Initialize to avoid UnboundLocalError in finally block
        files_saved = 0  # Initialize files_saved counter
        
        # Track AI call metadata for logging
        streaming_start_time = time.time()
        input_token_count = 0
        output_token_count = 0
        
        logger.info(f"Stream: User ID {user_id} | Model: {model} | Project: {project_uid} | Chat: {ischat} | len(files): {len(files)}")

        # Load or create context memory - properly initialize with memory key
        if project_uid:
            memory_key = memory_service._sanitize_memory_key(project_uid)
            langchain_memory = memory_service._get_or_create_langchain_memory(memory_key, workspace_id=workspace_id, user_id=user_id)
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
                # Run in thread to avoid blocking the async event loop (sync DB/file I/O)
                await asyncio.to_thread(
                                            memory_service.add_conversation_turn,
                                            user_message=prompt,
                                            ai_response=files_context,
                                            project_uid=project_uid,
                                            project_id=project.id,
                                            user_id=user_id,
                                            workspace_id=workspace_id,
                                            phase=MemoryPhase.FILES
                                        )
                logger.info(f"🚀 STREAMING SERVICE: add_conversation_turn completed for {project_uid}:{MemoryPhase.FILES}")
                logger.info(f"💾 Added FILES context for {project_uid} - uploaded files auto-saved")
            else:
                logger.warning(f"⚠️ No file records found for project {project.id} with file IDs: {files}") 
        # Initialize the deployer with error handling
        try:
            deployer = ReactNodeDeployer()
            verceldeployer = VercelDeployer(token=settings.vercel_token, team_id=settings.vercel_team_id)
            logger.info("Deployment manager initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize deployer: {e}", exc_info=True)
            raise e
            deployer = None
        
        try:
            # Get conversation context using optimized phase-based logic
            context = ""
            if project_uid:
                logger.info(f"🔍 CONTEXT LOAD: Attempting to load context for project_uid={project_uid}, user_id={user_id}, workspace_id={workspace_id}")
                try:                   
                    # Fast single check: WEB phase first
                    # Using database memory_service singleton
                    # Run in thread to avoid blocking the async event loop (sync DB/file I/O)
                    web_context = await asyncio.to_thread(memory_service.get_phase_memory, project_uid, MemoryPhase.WEB, workspace_id=workspace_id, user_id=user_id)
                    chat_context = await asyncio.to_thread(memory_service.get_phase_memory, project_uid, MemoryPhase.CHAT, workspace_id=workspace_id, user_id=user_id)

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
                        # Run in thread to avoid blocking the async event loop (sync DB/file I/O)
                        context = await asyncio.to_thread(memory_service.get_all_phases_memory_new, project_uid, workspace_id=workspace_id, user_id=user_id)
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
            
            # Initialize model manager once for reuse throughout generation
            model_manager = ModelManager()
            
            # ═══════════════════════════════════════════════════════════════════════════
            # GENERIC MESSAGE VALIDATION - Check if prompt is conversational or requires implementation
            # Skip validation for error-fix/retry requests — they are always IMPLEMENTATION
            # ═══════════════════════════════════════════════════════════════════════════
            if errors and isinstance(errors, dict) and errors.get("message", "").strip():
                logger.info(f"⚡ Skipping generic validation — error-fix request (retry_count={errors.get('retry_count', 0)})")
                is_generic = False
                generic_generator = None
            else:
                is_generic, generic_generator = await StreamingService.handle_generic_message_validation(
                    prompt=prompt,
                    context=context,
                    user_id=user_id,
                    project_uid=project_uid,
                    project=project,
                    db=db,
                    model_manager=model_manager,
                    parser=parser
                )
            
            # If generic message, yield all events and exit early
            if is_generic:
                async for event in generic_generator:
                    yield event
                return  # Exit early - no code generation needed
            
            # ═══════════════════════════════════════════════════════════════════════════
            # CONTINUE WITH NORMAL PROCESSING (if not generic)
            # ═══════════════════════════════════════════════════════════════════════════
            
            # Choose prompt based on chat mode with context
            if ischat:
                # Use discussion prompt for all chat scenarios (generic and technical)
                combined_context = context
                if files_context:
                    combined_context = f"{context}\n\n{files_context}" if context else files_context
                
                full_prompt = DiscussionPrompts.get_discussion_prompt(prompt, context=combined_context)
                logger.info(f"🗣️ Using discussion mode for session {project_uid} - no file generation")
            else:
                # Get dev mode status from project (database-driven, single source of truth)
                dev_mode_enabled = None
                if project and hasattr(project, 'dev_mode'):
                    dev_mode_enabled = project.dev_mode
                    logger.info(f"🔧 Dev mode status for project {project_uid}: {dev_mode_enabled}")
                
                # PRE-GENERATION VALIDATION: Validate routing logic before detection/generation
                from app.prompts.v1.prompt_routing_validator import PromptRoutingValidator
                
                is_valid, validation_msg = PromptRoutingValidator.validate_pre_generation(
                    dev_mode=dev_mode_enabled,
                    is_chat=ischat,
                    project_uid=project_uid
                )
                
                if not is_valid:
                    logger.error(f"❌ Pre-generation validation failed: {validation_msg}")
                    error_event = {
                        "event": "error",
                        "data": {
                            "message": f"Routing validation error: {validation_msg}",
                            "error": True
                        }
                    }
                    yield f"data: {json.dumps(error_event)}\n\n"
                    return
                
                # Determine if third-party detection should run (before actual detection)
                # Third-party detection ONLY runs when dev_mode is enabled AND not in chat mode
                # This ensures backend integrations are only detected when backend features are enabled
                should_detect = False  # Default to false
                detection_reason = ""
                
                if ischat:
                    should_detect = False
                    detection_reason = "⏭️ Skipping third-party detection (chat mode)"
                elif not dev_mode_enabled:
                    should_detect = False
                    detection_reason = "⏭️ Skipping third-party detection (dev_mode disabled)"
                else:
                    should_detect = True
                    detection_reason = "🔍 Running third-party detection (dev_mode enabled + implementation mode)"
                
                logger.info(detection_reason)
                
                # Dev mode detection: Analyze if backend is needed when dev_mode is disabled
                if dev_mode_enabled is False:
                    try:
                        logger.info(f"🔍 Running dev mode detection for project {project_uid}")
                        requires_backend = await streaming_operations.check_backend_required(
                            user_prompt=prompt,
                            preferred_model=(model or "openai").lower(),
                            db=db,
                            user_id=user_id,
                            project_uid=project_uid
                        )
                        
                        if requires_backend:
                            logger.info(f"✅ Backend detected as required - emitting savdevmode event")
                            # Emit dev mode event
                            dev_mode_event = streaming_operations.get_dev_mode_event(project_uid)
                            yield f"data: {json.dumps(dev_mode_event)}\n\n"
                            logger.info(f"📡 Emitted savdevmode event for project {project_uid}")
                        else:
                            logger.info(f"✅ Backend not required - proceeding with frontend-only generation")
                    except Exception as detection_error:
                        logger.error(f"❌ Dev mode detection failed: {detection_error}", exc_info=True)
                        requires_backend = True
                
                # Third-party integration detection (only when validator approves)
                detected_services = None
                if should_detect:
                    try:
                        logger.info(f"🔍 Running third-party detection for project {project_uid}")
                        # Run detection in thread pool to avoid blocking
                        detection_result: ThirdPartyDetectionResult = await asyncio.to_thread(
                            third_party_detection_service.detect_integrations,
                            user_prompt=prompt,
                            preferred_model=(model or "openai").lower()
                        )
                        
                        print(f"🔍 [THIRD-PARTY] Detection result: {detection_result.total_services} services found")
                        
                        if detection_result.total_services > 0:
                            detected_services = detection_result.services
                            service_names = ', '.join([s.service_name for s in detected_services])
                            logger.info(f"✅ [THIRD-PARTY] Detected services: {service_names}")
                            logger.info(
                                f"✅ Detected {detection_result.total_services} third-party services: "
                                f"{service_names}"
                            )
                            
                            # Emit SSE event with detected services (non-blocking)
                            third_party_event = {
                                "event": "third_party_detected",
                                "data": {
                                    "services": [{
                                        "service_name": s.service_name,
                                        "npm_package": s.npm_package,
                                        "env_variables": s.env_variables,
                                        "credential_message": s.credential_message,
                                        "setup_code_summary": s.setup_code_summary,
                                        "deployment_target": getattr(s, 'deployment_target', 'backend')
                                    } for s in detected_services],
                                    "total_services": detection_result.total_services,
                                    "total_env_vars": detection_result.total_env_vars,
                                    "project_uid": project_uid
                                }
                            }
                            print(f"📡 [THIRD-PARTY] Emitting SSE event with {detection_result.total_services} services")
                            
                            # Store third-party data in parser for chat history
                            parser.handle_third_party_event(third_party_event['data']['services'])
                            
                            # Yield in the format expected by worker parser: data: {"event": "...", "data": {...}}
                            yield f"data: {json.dumps({'event': 'third_party_detected', 'data': third_party_event['data']})}\n\n"
                            logger.info(f"📡 Emitted third_party_detected event for project {project_uid}")
                        else:
                            print(f"ℹ️ [THIRD-PARTY] No services detected for project {project_uid}")
                            logger.info(f"ℹ️ No third-party services detected for project {project_uid}")
                    
                    except Exception as e:
                        print(f"❌ [THIRD-PARTY] Detection failed: {e}")
                        logger.error(f"❌ Third-party detection failed: {e}", exc_info=True)
                        # Continue generation even if detection fails (fail gracefully)
                        detected_services = None
                else:
                    print(f"⏭️ [THIRD-PARTY] Skipping - chat mode for {project_uid}")
                    logger.info(f"⏭️ Skipping third-party detection (chat mode) for project {project_uid}")
                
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
                
                full_prompt = StaticPromptHandler.get_system_prompt(
                    prompt, 
                    context=combined_context, 
                    dev_mode=dev_mode_enabled,
                    third_party_services=detected_services
                )
                logger.info(f"🚀 Using implementation mode for project {project_uid} with context, existing files, uploaded files, dev_mode={dev_mode_enabled}, and {len(detected_services) if detected_services else 0} third-party services")
            
            logger.info(f"🚀 Starting generation for project {project_uid} | Chat: {ischat}")
            
            # Initialize heartbeat handler
            heartbeat_handler = HeartbeatHandler(interval=SSE_HEARTBEAT_INTERVAL)
            
            # Send initial connection heartbeat
            yield heartbeat_handler.get_heartbeat_sse()
            
            # Initialize streaming using model manager with automatic fallback
            model_manager = ModelManager()
            preferred_model = (model or "openai").lower()
            logger.info(
                f"🤖 Preferred streaming model '{preferred_model}' requested for project {project_uid}"
            )
            stream_iterator = model_manager.stream_with_fallback(
                full_prompt,
                preferred_model=preferred_model,
                apply_template=False,
            )

            loop = asyncio.get_running_loop()

            def _run_streaming():
                try:
                    for chunk in stream_iterator:
                        if not chunk:
                            continue
                        loop.call_soon_threadsafe(
                            queue.put_nowait,
                            {"type": "token", "content": chunk},
                        )
                    loop.call_soon_threadsafe(queue.put_nowait, {"type": "done"})
                except Exception as exc:
                    loop.call_soon_threadsafe(
                        queue.put_nowait, {"type": "error", "content": str(exc)}
                    )

            # Debug logging for development only (sanitized)
            logger.info(f"📝 Prompt - {full_prompt} chars for project {project_uid}")

            # Start generation in a background thread to avoid blocking the event loop
            generation_task = asyncio.create_task(asyncio.to_thread(_run_streaming))
            project_path = None
            final_result = None  # Initialize to track artifacts
            
            # Generic streaming loop
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=1.5)
                    
                    if event["type"] == "token":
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
                        # Calculate streaming execution time
                        streaming_execution_time = time.time() - streaming_start_time
                        
                        # Estimate token counts (rough estimation: ~4 chars per token)
                        input_token_count = len(full_prompt) // 4
                        output_token_count = len(ai_response_content) // 4
                        
                        # Log the AI streaming call
                        if db and user_id:
                            prompt_type = "chat_generation" if ischat else "website_generation"
                            log_ai_api_call(
                                db=db,
                                user_id=user_id,
                                ai_provider="claude",
                                model="claude-sonnet-4",
                                prompt_type=prompt_type,
                                execution_seconds=streaming_execution_time,
                                input_tokens=input_token_count,
                                output_tokens=output_token_count,
                                project_uid=project_uid
                            )
                            logger.info(f"📊 Logged AI streaming call: {input_token_count} input tokens, {output_token_count} output tokens, {streaming_execution_time:.2f}s")
                        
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
                                logger.error(f"❌ Failed to update ai_generation checkpoint: {checkpoint_err}", exc_info=True)
                        
                        if project_uid and ai_response_content.strip():
                            try:
                                if ischat:
                                    # Save chat mode conversation to CHAT phase (accumulate)
                                    # Run in thread to avoid blocking the async event loop
                                    await asyncio.to_thread(
                                        memory_service.add_conversation_turn,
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
                                    logger.info(f"🚀 STREAMING SERVICE: Calling replace_phase_memory for WEB phase...")
                                    if selected_element is not None:
                                        prompt = selected_element_prompt
                                    # Run in thread to avoid blocking the async event loop
                                    await asyncio.to_thread(
                                        memory_service.replace_phase_memory,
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
                                logger.error(f"Failed to save conversation to phase: {e}", exc_info=True)
                        elif not project_uid:
                            logger.warning(f"⚠️ No project_uid provided for phase save (chat: {ischat})")

                        if ischat:
                            # Chat mode - no file generation, just send completion
                            logger.info("✅ Chat consultation complete - no files generated")
                            
                            # Mark session as completed since chat mode doesn't involve files/deployment
                            if project_uid:
                                try:
                                    await SessionService.update_status(
                                        project_uid=project_uid,
                                        status=SessionStatus.COMPLETED
                                    )
                                    logger.info(f"✅ Session {project_uid} marked as COMPLETED (chat mode)")
                                except Exception as status_err:
                                    logger.error(f"❌ Failed to update session status: {status_err}", exc_info=True)
                            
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
                            # Implementation mode - parse final result first
                            logger.info("✅ Generation complete - parsing final result")
                            final_result = parser.get_final_result()
                            
                            # Artifacts found - save files
                            logger.info(f"✅ Final result parsed - found {len(final_result['artifact'])} files")
                            
                            # Save artifact files to project folder with retry logic
                            files_saved = 0
                            if project_uid:
                                logger.info(f"💾 Saving Artifacts for {project_uid}: {len(final_result['artifact'])} files")
                                
                                # Wrap file save with checkpoint retry logic
                                try:
                                    project_path, saved_files = await execute_checkpoint_with_retry(
                                        checkpoint_name="file_saved",
                                        project_uid=project_uid,
                                        job_type="generation",
                                        operation_func=lambda: streaming_operations.file_save_operation(
                                            final_result['artifact'], 
                                            project_uid
                                        )
                                    )
                                    
                                    logger.info(f"💾 Saved {len(saved_files)} files to {project_path}")
                                    files_saved = len(final_result['artifact'])
                                    
                                except Exception as save_err:
                                    logger.error(f"❌ File save failed after retries: {save_err}", exc_info=True)
                                    # Checkpoint status already updated by retry helper
                                    project_path = None
                                    saved_files = []
                            else:
                                logger.error(f"No project_uid provided for saving artifacts", exc_info=True)
                                
                            
                        # Trigger Git operations BEFORE sending completion event
                        # If Git/deploy fails, we send error event instead of completion
                        git_deployment_success = True
                        git_error_message = None
                        
                        if not ischat and project_path and project_uid and saved_files:
                            logger.info(f"🔄 Starting Git operations for {project_uid}")
                            try:
                                base_dir = Path(STATIC_FILES_PATH) / project_uid
                                copy_template_files(project_path)
                                
                                # Git commit with checkpoint retry logic
                                try:
                                    await execute_checkpoint_with_retry(
                                        checkpoint_name="git_commit",
                                        project_uid=project_uid,
                                        job_type="generation",
                                        operation_func=lambda: streaming_operations.git_commit_operation(
                                            project_uid, 
                                            base_dir, 
                                            saved_files
                                        )
                                    )
                                    logger.info(f"✅ Git commit completed for {project_uid}")
                                except Exception as git_err:
                                    logger.error(f"❌ Git commit failed after retries: {git_err}", exc_info=True)
                                    git_deployment_success = False
                                    git_error_message = f"Git commit failed: {str(git_err)}"
                                    raise  # Re-raise to trigger outer exception handler
                                
                                # Push code to GitHub
                                try:
                                    await streaming_operations.github_push_with_checkpoint(
                                        project_uid, 
                                        project_path, 
                                        saved_files
                                    )
                                    logger.info(f"✅ GitHub push completed for {project_uid}")
                                except Exception as push_err:
                                    logger.error(f"❌ GitHub push failed: {push_err}", exc_info=True)
                                    git_deployment_success = False
                                    git_error_message = f"GitHub push failed: {str(push_err)}"
                                    raise  # Re-raise to trigger outer exception handler
                                
                            except Exception as git_err:
                                logger.error(f"❌ Git/GitHub operations failed for {project_uid}: {git_err}", exc_info=True)
                                git_deployment_success = False
                                if not git_error_message:
                                    git_error_message = f"Git/GitHub operations failed: {str(git_err)}"
                        
                        # Send completion or error event based on Git/deploy success
                        if git_deployment_success:
                            # Always send normal completion event (devmode content already streamed during generation)
                            final_completion_event = parser.get_completion_event(project_uid, files_saved)
                            final_completion_event["data"]["ischat"] = False
                            yield f"data: {json.dumps(final_completion_event)}\n\n"
                            
                            # Log if devmode message was present (informational only)
                            devmode_message = final_result.get('devmode', '').strip()
                            if devmode_message:
                                logger.info(f"ℹ️ Dev Mode content was streamed - {files_saved} frontend files generated with localStorage")
                        else:
                            # Send error event for Git/deploy failure
                            error_event = {
                                "event": "error",
                                "data": {
                                    "message_id": getattr(parser, 'message_id', 'unknown'),
                                    "content": git_error_message or "Git/GitHub deployment failed after retries",
                                    "is_done": True,
                                    "error": True,
                                    "ischat": ischat,
                                    "project_uid": project_uid
                                }
                            }
                            yield f"data: {json.dumps(error_event)}\n\n"
                        
                        break
                    
                    elif event["type"] == "error":
                        logger.error(f"❌ Generation error: {event}", exc_info=True)
                        
                        # Note: Worker's error event handler will update session status to FAILED
                        # This avoids duplicate status updates and race conditions
                        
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
                        is_generation_error = True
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
            logger.info("✅ Generation task fully awaited")

        except Exception as e:
            logger.error(f"💥 Stream generation failed: {e}", exc_info=True)
            
            # Note: Worker's error event handler will update session status to FAILED
            # This avoids duplicate status updates and race conditions
            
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
            is_generation_error = True
        
        finally:
            # Save chat history before cleanup with user prompt
            parser.user_prompt = prompt  # Pass the user prompt to parser
            parser.chat_mode_content = chat_mode_content  # Pass chat content (populated in chat mode or for generic responses)
    
            parser.finalize_chat_history()
            
            logger.info("🔚 Stream generation finished")
            
            # Generate/update project summary (non-chat mode only)
            if not ischat and project_uid and not is_generation_error:
                try:
                    logger.info(f"📝 Starting project summary generation for {project_uid}")
                    
                    # Get or create database session first
                    db_session = db if db else next(get_db())
                    
                    # Get existing project summary from memory
                    # Run in thread to avoid blocking the async event loop
                    existing_summary = await asyncio.to_thread(
                        memory_service.get_phase_memory,
                        project_uid, 
                        MemoryPhase.PROJECT_SUMMARY,
                        workspace_id=workspace_id,
                        user_id=user_id
                    )
                    
                    # Initialize database session first
                    db_session = db if db else next(get_db())
                    
                    # Generate or update project summary
                    summary_prompt = get_project_summary_prompt(prompt, existing_summary if existing_summary else None)
                    model_manager = ModelManager()
                    # Run in thread to avoid blocking the async event loop (sync HTTP call)
                    project_summary, summary_metadata = await asyncio.to_thread(
                        model_manager.query_model_question,
                        prompt=summary_prompt,
                        model_type="openai"
                    )
                    
                    project_summary = project_summary.strip()
                    logger.info(f"✅ Generated project summary ({len(project_summary)} chars)")
                    
                    # Log the project summary generation AI call
                    try:
                        log_ai_api_call(
                            db=db_session,
                            user_id=user_id,
                            ai_provider=summary_metadata.get("provider", "openai"),
                            model=summary_metadata.get("model_name", "gpt-4.1"),
                            prompt_type="project_summary_generation",
                            execution_seconds=summary_metadata.get("execution_time", 0.0),
                            input_tokens=summary_metadata.get("input_tokens"),
                            output_tokens=summary_metadata.get("output_tokens"),
                            project_uid=project_uid
                        )
                    except Exception as log_error:
                        logger.warning(f"⚠️ Failed to log AI call for summary generation: {log_error}")
                                        
                    # Save project summary to database
                    try:
                        project_service = ProjectService(db_session)
                        project_obj = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
                        if project_obj:
                            project_obj.project_summary = project_summary
                            db_session.commit()
                            logger.info(f"💾 Saved project summary to database for {project_uid}")
                        else:
                            logger.warning(f"⚠️ Project not found for saving summary: {project_uid}")
                    except Exception as db_error:
                        logger.error(f"❌ Failed to save project summary to database: {db_error}", exc_info=True)
                        try:
                            db_session.rollback()
                        except:
                            logger.error("❌ Failed to rollback database session after summary save error", exc_info=True)
                    
                except Exception as summary_error:
                    logger.error(f"❌ Project summary generation failed: {summary_error}", exc_info=True)
            
            # Skip all deployment/preview logic in chat mode or if no artifacts generated
            if ischat or (final_result and not final_result.get('artifact') and not is_generation_error):
                try:
                    logger.info(f"🧹 Clearing LangChain memory after successful deployment for {project_uid}")
                    # memory_service.clear_conversation(project_uid=project_uid)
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

                # Send deployment started event
                deployment_started_event = {
                    "event": "deployment_progress",
                    "data": {
                        "step": "deployment_started",
                        "message": "Preparing your application for deployment...",
                        "status": "processing",
                        "project_uid": project_uid
                    }
                }
                yield f"data: {json.dumps(deployment_started_event)}\n\n"

                # 🆕 STEP 1: ALLOCATE SUPABASE & DEPLOY BACKEND FIRST (if backend folder exists)
                backend_app_url = None  # Initialize backend URL
                
                # Use Git-based folder detection (consistent & reliable approach)
                # Benefits:
                # 1. Works even if project_path is None
                # 2. Checks actual committed files in Git repository
                # 3. Consistent with deployment which pulls from Git
                # 4. Avoids filesystem path issues and race conditions
                backend_exists = False
                tests_folder_exists = False
                
                try:

                    
                    logger.info(f"🔍 Checking for backend/tests folders via Git for {project_uid}")
                    
                    # Fetch repository tree from Git (development branch)
                    tree_result = github_service.get_repository_tree(project_uid, branch="development")
                    
                    if tree_result.get("success") and tree_result.get("files"):
                        files = tree_result.get("files", {})
                        
                        # Check if any file starts with 'backend/'
                        backend_files = [f for f in files.keys() if f.startswith('backend/')]
                        backend_exists = len(backend_files) > 0
                        
                        # Check if any file starts with 'backend/tests/'
                        test_files = [f for f in files.keys() if f.startswith('backend/tests/')]
                        tests_folder_exists = len(test_files) > 0
                        
                        if backend_exists:
                            logger.info(f"✅ Backend folder detected in Git ({len(backend_files)} files found)")
                        if tests_folder_exists:
                            logger.info(f"✅ Tests folder detected in Git ({len(test_files)} test files found)")
                    else:
                        logger.warning(f"⚠️ Failed to fetch Git tree for {project_uid}: {tree_result.get('error')}")
                        
                except Exception as git_check_err:
                    logger.error(f"❌ Git-based folder check failed for {project_uid}: {git_check_err}")
                    # Fallback: backend_exists and tests_folder_exists remain False
                
                # Only deploy backend if backend folder exists in Git repository
                if backend_exists:
                    logger.info(f"✅ Backend folder verified in Git - proceeding with deployment")
                    
                    # Check if backend files changed in the last commit on development branch
                    try:
                        logger.info(f"🔍 Checking last commit on development branch for backend changes...")
                        
                        # Get the last commit on development branch
                        commits_result = await github_service.get_commits_async(
                            project_uid=project_uid,
                            branch="development",
                            per_page=1
                        )
                        
                        backend_files_changed = False
                        
                        if commits_result.get('success') and commits_result.get('commits'):
                            last_commit = commits_result['commits'][0]
                            commit_sha = last_commit.get('sha')
                            commit_message = last_commit.get('message', 'N/A')
                            
                            logger.info(f"📌 Last commit: {commit_sha[:8]} - {commit_message}")
                            
                            # Get files changed in this commit
                            commit_details = await github_service.get_commit_details_async(
                                project_uid=project_uid,
                                commit_sha=commit_sha
                            )
                            
                            if commit_details.get('success') and commit_details.get('files'):
                                changed_files = commit_details['files']
                                
                                # Check if any file in backend/ folder was changed
                                backend_changed_files = [f for f in changed_files if f.startswith('backend/')]
                                
                                if backend_changed_files:
                                    backend_files_changed = True
                                    logger.info(f"✅ Backend files changed in last commit ({len(backend_changed_files)} files)")
                                    for file in backend_changed_files[:5]:  # Log first 5 files
                                        logger.info(f"   - {file}")
                                else:
                                    logger.info(f"⏭️ No backend files changed in last commit")
                            else:
                                logger.warning(f"⚠️ Failed to get commit details: {commit_details.get('error')}")
                                # Default to true if we can't determine (fail-safe)
                                backend_files_changed = True
                        else:
                            logger.warning(f"⚠️ Failed to get commits: {commits_result.get('error')}")
                            # Default to true if we can't determine (fail-safe)
                            backend_files_changed = True
                        
                    except Exception as commit_check_err:
                        logger.error(f"❌ Failed to check commit changes: {commit_check_err}")
                        # Default to true if check fails (fail-safe)
                        backend_files_changed = True
                    
                    # Only proceed with Fly deployment if backend files changed
                    if not backend_files_changed:
                        logger.info(f"⏭️ Skipping Fly deployment - no backend changes detected")
                        
                        # Send skip event to frontend
                        backend_skip_event = {
                            "event": "deployment_progress",
                            "data": {
                                "step": "backend_deployment_skipped",
                                "message": "No backend changes detected - skipping backend deployment",
                                "status": "skipped",
                                "project_uid": project_uid
                            }
                        }
                        yield f"data: {json.dumps(backend_skip_event)}\n\n"
                        
                        # Skip the rest of Fly deployment logic
                        # Continue to frontend deployment (backend_app_url will remain None)
                    else:
                        logger.info(f"✅ Backend changes detected - proceeding with Fly deployment")
                        
                        # Send backend deployment started event
                        backend_deployment_event = {
                            "event": "deployment_progress",
                            "data": {
                                "step": "backend_deployment_started",
                                "message": "Setting up backend server components for you...",
                                "status": "processing",
                                "project_uid": project_uid
                            }
                        }
                        yield f"data: {json.dumps(backend_deployment_event)}\n\n"
                        
                        try:
                            logger.info(f"🗄️ Starting backend deployment workflow for {project_uid}...")
                            
                            # Initialize Supabase pool service
                            supabase_service = SupabaseDBService()
                            pool_service = SupabaseProjectPoolService(supabase_service)
                            
                            # Check if project already has a Supabase project allocated
                            existing_allocation = pool_service.get_project_by_backend_uid(db, project_uid)
                        
                            if existing_allocation:
                                logger.info(f"✅ Supabase project already allocated: {existing_allocation.supabase_project_id}")
                                logger.info(f"   Project Name: {existing_allocation.supabase_project_name}")
                                logger.info(f"   Allocated At: {existing_allocation.allocated_at}")
                                allocated_project = existing_allocation
                            else:
                                # Allocate a new Supabase project from pool
                                try:
                                    allocated_project = pool_service.allocate_project_to_backend(db, project_uid)
                                    
                                    logger.info(f"✅ Supabase project allocated successfully")
                                    logger.info(f"   Supabase Project ID: {allocated_project.supabase_project_id}")
                                    logger.info(f"   Supabase Project Name: {allocated_project.supabase_project_name}")
                                    logger.info(f"   Backend Project UID: {project_uid}")
                                    
                                except ValueError as ve:
                                    # No unallocated projects available
                                    logger.error(f"❌ Supabase allocation failed - no available projects in pool: {ve}")
                                    logger.warning(f"⚠️ Admin action required: Create more Supabase projects in the pool")
                                    raise
                            
                            # Update deployment record with database connection strings
                            try:
                                # Configure session to prevent expiration during long async operations
                                db_session = db if db else next(get_db())
                                db_session.expire_on_commit = False  # Prevent objects from expiring after commit
                                
                                # Store IDs for later queries (more robust than holding objects)
                                project_id = project.id
                                
                                # Get or create deployment record for this project
                                deployment_record = db_session.query(Deployment).filter(Deployment.project_id == project_id).first()
                                deployment_record_id = deployment_record.id if deployment_record else None
                                
                                if deployment_record:
                                    deployment_record.db_conn_dev_string = allocated_project.connection_config.get('development')
                                    deployment_record.db_conn_prod_string = allocated_project.connection_config.get('main')
                                    db_session.commit()
                                    logger.info(f"✅ Updated deployment record with database connection strings")
                                else:
                                    logger.warning(f"⚠️ No deployment record found for project {project_uid}")
                            except Exception as update_err:
                                logger.error(f"❌ Failed to update deployment with connection strings: {update_err}")
                                db_session.rollback()
                        
                            # Add database connection strings to GitHub repository secrets
                            try:
                                
                                logger.info(f"🔐 Adding database connection strings to GitHub repository secrets...")
                                
                                # Prepare secrets dictionary
                                github_secrets = {
                                    'DATABASE_URL_DEV': allocated_project.connection_config.get('development'),
                                    'DATABASE_URL_PROD': allocated_project.connection_config.get('main')
                                }
                                
                                # Add secrets to GitHub repository (async)
                                secrets_result = await github_service.create_repository_secrets_async(
                                    project_uid=project_uid,
                                    secrets=github_secrets
                                )
                                
                                if secrets_result.get('success'):
                                    logger.info(f"✅ Database connection strings added to GitHub secrets")
                                    logger.info(f"   Secrets created: DATABASE_URL_DEV, DATABASE_URL_PROD")
                                else:
                                    logger.error(f"❌ Failed to add GitHub secrets: {secrets_result.get('error')}")
                            
                            except Exception as secrets_err:
                                logger.error(f"❌ GitHub secrets creation error: {secrets_err}", exc_info=True)
                            
                            # 🚀 Deploy Backend to Fly.io
                            try:
                                logger.info(f"🚀 Starting Fly.io backend deployment for project {project_uid}")
                                
                                # Re-query deployment record by ID (most robust after async operations)
                                deployment_record = None
                                if deployment_record_id:
                                    deployment_record = db_session.query(Deployment).filter(Deployment.id == deployment_record_id).first()
                                
                                # Get GitHub URL from deployment record
                                if not deployment_record:
                                    logger.error(f"❌ No deployment record found for project {project_uid}")
                                    raise ValueError(f"Deployment record not found for project {project_uid}")
                                
                                github_repo_url = deployment_record.github_repo_url
                                if not github_repo_url:
                                    logger.error(f"❌ No GitHub repo URL found for deployment {deployment_record.id}")
                                else:
                                    logger.info(f"📦 GitHub repo URL: {github_repo_url}")
                                    
                                    # Initialize Fly deployer with GitHub token
                                    fly_deployer = FlyBackendDeployer(
                                        fly_api_token=settings.fly_api_token,
                                        github_token=settings.repo_token
                                    )
                                    
                                    # Generate Fly app name with environment prefix (consistent with GitHub/Vercel naming)
                                    fly_app_name = f"{GITHUB_REPO_PREFIX}backend-{project_uid}-development"
                                    logger.info(f"🏷️ Fly app name: {fly_app_name}")
                                    logger.info(f"🌍 Environment prefix: {GITHUB_REPO_PREFIX}")
                                    
                                    # Use development connection string for development environment
                                    database_url = allocated_project.connection_config.get('development')
                                    
                                    # Deploy backend to Fly.io (handles app creation, secrets, deployment internally)
                                    logger.info(f"🚀 Deploying backend to Fly.io with database URL...")
                                    fly_result = fly_deployer.deploy_from_github(
                                        github_url=github_repo_url,
                                        app_name=fly_app_name,
                                        branch="development",
                                        backend_folder="backend",
                                        environment="development",
                                        database_url=database_url
                                    )
                                    
                                    if fly_result.get('success'):
                                        backend_app_url = fly_result.get('app_url')
                                        logger.info(f"✅ Backend deployed successfully to Fly.io")
                                        logger.info(f"   Fly App URL: {backend_app_url}")
                                        
                                        # Send backend deployment complete event
                                        backend_complete_event = {
                                            "event": "deployment_progress",
                                            "data": {
                                                "step": "backend_deployment_complete",
                                                "message": "Backend server is up and running!",
                                                "status": "completed",
                                                "project_uid": project_uid
                                            }
                                        }
                                        yield f"data: {json.dumps(backend_complete_event)}\n\n"
                                        
                                        # Perform health check
                                        health_check_status = "warning"
                                        health_check_message = "Server deployed but health verification incomplete"
                                        health_check_failed = False
                                        
                                        try:
                                            async with httpx.AsyncClient(timeout=30.0) as client:
                                                response = await client.get(f"{backend_app_url}/health")
                                                if response.status_code == 200:
                                                    logger.info(f"✅ Health check passed - Backend responding with 200")
                                                    health_check_status = "success"
                                                    health_check_message = "Health check passed - Server is ready"
                                                else:
                                                    logger.warning(f"⚠️ Health check returned {response.status_code}")
                                                    health_check_status = "error"
                                                    health_check_message = f"Health check failed - Server returned status {response.status_code}"
                                                    health_check_failed = True
                                        except Exception as e:
                                            logger.error(f"❌ Health check failed: {e}")
                                            health_check_status = "error"
                                            health_check_message = f"Health check failed: {str(e)}"
                                            health_check_failed = True
                                        
                                        # If health check failed, fetch logs and extract errors
                                        if health_check_failed:
                                            logger.error(f"❌ Health check failed - fetching logs and extracting errors...")
                                            
                                            # Fetch Fly logs
                                            fly_logs = await streaming_operations.get_fly_deployment_logs(fly_app_name, project_uid)
                                            
                                            # Extract clean errors using existing LLM flow
                                            extracted_errors = await streaming_operations.extract_test_errors_operation(
                                                test_result=fly_logs,
                                                project_uid=project_uid,
                                                db=db,
                                                user_id=user_id
                                            )
                                            
                                            # Format error logs
                                            if extracted_errors:
                                                error_summary = extracted_errors.get('error_summary', 'Unknown error')
                                                error_logs = f"{health_check_message}\n\nError: {error_summary}"
                                            else:
                                                # Fallback to raw logs if extraction fails
                                                error_logs = f"{health_check_message}\n\nLogs:\n{fly_logs.get('stdout', '')[:800]}"
                                            
                                            # Send backend deployment failed event
                                            deployment_failed_event = {
                                                "event": "backend_deployment_failed",
                                                "data": {
                                                    "error_logs": error_logs,
                                                    "is_done": True,
                                                    "project_uid": project_uid
                                                }
                                            }
                                            
                                            logger.info(f"📡 Sending backend_deployment_failed event")
                                            yield f"data: {json.dumps(deployment_failed_event)}\n\n"
                                            
                                            # Send final done event to close stream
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
                                            return  # Stop deployment flow - do NOT run tests
                                        
                                        else:
                                            # Health check succeeded - backend is ready
                                            logger.info(f"✅ Health check passed - backend is ready")
                                            
                                            # Send health check success event
                                            health_check_event = {
                                                "event": "deployment_progress",
                                                "data": {
                                                    "step": "backend_health_check",
                                                    "message": health_check_message,
                                                    "status": health_check_status,
                                                    "project_uid": project_uid
                                                }
                                            }
                                            yield f"data: {json.dumps(health_check_event)}\n\n"
                                            
                                            # Note: Tests will run after frontend deployment completes
                                        
                                        # Update deployment record with backend preview URL (only if health check passed)
                                        try:
                                            # Re-query objects by ID after long async operation (most robust approach)
                                            if deployment_record_id:
                                                fresh_deployment = db_session.query(Deployment).filter(Deployment.id == deployment_record_id).first()
                                                if fresh_deployment:
                                                    fresh_deployment.backend_preview_url = backend_app_url
                                                    logger.info(f"✅ Updated deployment record with backend preview URL")
                                                else:
                                                    logger.warning(f"⚠️ Deployment record not found after re-query")
                                            else:
                                                logger.warning(f"⚠️ No deployment record ID available")
                                            
                                            # Re-query project by ID to ensure fresh instance
                                            if project_id:
                                                fresh_project = db_session.query(Project).filter(Project.id == project_id).first()
                                                if fresh_project:
                                                    fresh_project.backend_preview_url = backend_app_url
                                                    logger.info(f"✅ Updated project with backend preview URL: {backend_app_url}")
                                                else:
                                                    logger.warning(f"⚠️ Project not found after re-query for {project_uid}")
                                            else:
                                                logger.warning(f"⚠️ Project ID not available")
                                            
                                            # Commit all updates together
                                            db_session.commit()
                                            logger.info(f"✅ Backend URL updates committed successfully")
                                            
                                        except Exception as project_update_err:
                                            logger.error(f"❌ Failed to update project/deployment with backend URL: {project_update_err}", exc_info=True)
                                            try:
                                                db_session.rollback()
                                            except:
                                                pass
                                        
                                    else:
                                        logger.error(f"❌ Fly.io deployment failed: {fly_result.get('error')}")
                                        
                                        # Send deployment failure event to frontend
                                        backend_failure_event = {
                                            "event": "deployment_failed",
                                            "data": {
                                                "error_logs": f"Backend deployment failed: {fly_result.get('error', 'Unknown error')}",
                                                "deployment_type": "backend",
                                                "app_name": fly_app_name,
                                                "is_done": False,
                                                "error": True,
                                                "project_uid": project_uid
                                            }
                                        }
                                        yield f"data: {json.dumps(backend_failure_event)}\n\n"
                                        
                            except Exception as fly_err:
                                logger.error(f"❌ Fly.io deployment error: {fly_err}", exc_info=True)
                                
                                # Send deployment failure event to frontend
                                fly_exception_event = {
                                    "event": "deployment_failed",
                                    "data": {
                                        "error_logs": f"Fly.io deployment exception: {str(fly_err)}",
                                        "deployment_type": "backend",
                                        "is_done": False,
                                        "error": True,
                                        "project_uid": project_uid
                                    }
                                }
                                yield f"data: {json.dumps(fly_exception_event)}\n\n"
                            
                        except Exception as allocation_err:
                            logger.error(f"❌ Backend deployment workflow error: {allocation_err}", exc_info=True)
                            
                            # Send deployment failure event to frontend
                            allocation_failure_event = {
                                "event": "deployment_failed",
                                "data": {
                                    "error_logs": f"Backend deployment workflow failed: {str(allocation_err)}",
                                    "deployment_type": "backend",
                                    "is_done": False,
                                    "error": True,
                                    "project_uid": project_uid
                                }
                            }
                            yield f"data: {json.dumps(allocation_failure_event)}\n\n"
                else:
                    logger.info(f"ℹ️ Skipping backend deployment - no backend folder found for project {project_uid}")
                
                # 🆕 STEP 2: DEPLOY FRONTEND TO VERCEL (with backend URL if available)
                logger.info(f"🚀 Deploying frontend to Vercel for {project_uid}")
                
                # Send frontend deployment started event
                frontend_deployment_event = {
                    "event": "deployment_progress",
                    "data": {
                        "step": "frontend_deployment_started",
                        "message": "Final touches on the frontend - your application is almost ready...",
                        "status": "processing",
                        "project_uid": project_uid
                    }
                }
                yield f"data: {json.dumps(frontend_deployment_event)}\n\n"
                
                # Prepare environment variables for frontend
                frontend_env_vars = {}
                if backend_app_url:
                    frontend_env_vars['VITE_API_URL'] = backend_app_url
                    logger.info(f"🔗 Setting VITE_API_URL={backend_app_url} for frontend")
                
                try:
                    vercel_result = await streaming_operations.vercel_deployment_operation(
                        project_uid=project_uid,
                        project_path=project_path,
                        env_vars=frontend_env_vars if frontend_env_vars else None
                    )
                    logger.info(f"Deployment result React FE for {project_uid}: {vercel_result}")
                except Exception as deploy_err:
                    logger.info(f"🚨 Vercel deployment exception: {deploy_err}")
                    logger.error(f"❌ Frontend deployment exception for {project_uid}: {deploy_err}", exc_info=True)
                    vercel_result = {"status": "EXCEPTION", "error": str(deploy_err)}

                logger.info(f"vercel deployer result : {vercel_result}")
                if vercel_result and vercel_result.get('status') == 'READY':
                    logger.info(f"✅ Frontend deployment successful for {project_uid}")
                    app_url = copy.deepcopy(vercel_result['final_url'])
                    domains = vercel_result.get('domains', [])
                    
                    # Send deployment complete event
                    deployment_complete_event = {
                        "event": "deployment_progress",
                        "data": {
                            "step": "deployment_complete",
                            "message": "Your application is live and ready to use!",
                            "status": "completed",
                            "project_uid": project_uid
                        }
                    }
                    yield f"data: {json.dumps(deployment_complete_event)}\n\n"
                    
                    logger.info(f"✅ Frontend Preview URL for {project_uid}: {app_url}")
                    
                    # Run backend tests if backend exists and tests folder exists
                    if backend_exists and tests_folder_exists and backend_app_url:
                        logger.info(f"🧪 Running backend tests after successful frontend deployment...")
                        
                        # Send running tests event
                        running_tests_event = {
                            "event": "deployment_progress",
                            "data": {
                                "step": "running_tests",
                                "message": "Verifying application functionality...",
                                "status": "processing",
                                "project_uid": project_uid
                            }
                        }
                        yield f"data: {json.dumps(running_tests_event)}\n\n"
                        
                        test_result = fly_result.get('test_results')
                        
                        if test_result:
                            if test_result.get('success'):
                                logger.info(f"✅ All tests passed on deployed backend")
                                
                                # Send test success event to UI with is_done=false
                                test_success_event = {
                                    "event": "tests_success",
                                    "data": {
                                        "is_done": False,
                                        "project_uid": project_uid
                                    }
                                }
                                
                                if 'summary' in test_result:
                                    summary = test_result['summary']
                                    logger.info(f"   Test Summary: {summary.get('passed', 0)}/{summary.get('total', 0)} passed")
                                    test_success_event["data"]["message"] = f"All tests passed ({summary.get('passed', 0)}/{summary.get('total', 0)})"
                                    test_success_event["data"]["summary"] = summary
                                else:
                                    test_success_event["data"]["message"] = "All tests passed"
                                
                                yield f"data: {json.dumps(test_success_event)}\n\n"
                                logger.info(f"✅ Tests success event sent with is_done=false")
                                
                                # Send preview_success event after tests pass
                                yield f"data: {json.dumps({'event': 'preview_success', 'data': {'project_uid': project_uid, 'content': app_url}})}\n\n"
                                logger.info(f"✅ Preview success event sent after tests passed")
                            else:
                                logger.error(f"❌ Tests failed on deployed backend")
                                # Use str() instead of json.dumps() to avoid datetime serialization issues
                                logger.error(f"   Test result details: {str(test_result)}")
                                
                                # Extract clean error information using LLM via streaming_operations
                                cleaned_error_data = await streaming_operations.extract_test_errors_operation(
                                    test_result=test_result,
                                    project_uid=project_uid,
                                    db=db,
                                    user_id=user_id
                                )
                                
                                # Build error_logs from cleaned data or raw output
                                if cleaned_error_data:
                                    # Use LLM-cleaned error for better readability
                                    error_logs = f"{cleaned_error_data.get('error_summary', 'Unknown error')}\n\n"
                                    error_logs += f"File: {cleaned_error_data.get('failing_file', 'unknown')}\n"
                                    error_logs += f"Line: {cleaned_error_data.get('failing_line', 'unknown')}\n\n"
                                    error_logs += f"Error: {cleaned_error_data.get('error_message', 'No message')}\n\n"
                                    error_logs += f"Root Cause:\n{cleaned_error_data.get('root_cause', 'Unknown cause')}"
                                else:
                                    # Fallback to raw stdout if LLM extraction failed
                                    error_logs = test_result.get('stdout', '') or test_result.get('stderr', '') or 'Backend tests failed'
                                
                                # Send test failure event with is_done=true
                                test_failure_event = {
                                    "event": "tests_failed",
                                    "data": {
                                        "error_logs": error_logs,
                                        "is_done": True,
                                        "project_uid": project_uid
                                    }
                                }
                                
                                logger.info(f"📡 Sending tests_failed event with is_done=true")
                                logger.error(f"   Error logs: {error_logs[:200]}...")
                                if cleaned_error_data:
                                    logger.error(f"   Cleaned error: {cleaned_error_data.get('error_summary', 'N/A')}")
                                
                                yield f"data: {json.dumps(test_failure_event)}\n\n"
                                
                                # Send preview_success event after test failure
                                yield f"data: {json.dumps({'event': 'preview_success', 'data': {'project_uid': project_uid, 'content': app_url}})}\n\n"
                                logger.info(f"✅ Preview success event sent after test failure")
                        else:
                            logger.warning(f"⚠️ No test results available from deployment")
                            # Send preview_success even when test results are unavailable
                            yield f"data: {json.dumps({'event': 'preview_success', 'data': {'project_uid': project_uid, 'content': app_url}})}\n\n"
                            logger.info(f"✅ Preview success event sent (no test results)")
                    else:
                        # No tests to run - send preview_success immediately
                        yield f"data: {json.dumps({'event': 'preview_success', 'data': {'project_uid': project_uid, 'content': app_url}})}\n\n"
                        logger.info(f"✅ Preview success event sent (no tests to run)")
                    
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
                        logger.error(f"Failed to start background screenshot task for {project_uid}: {e}", exc_info=True)

                else:
                    logger.error(f"❌ Frontend deployment failed for {project_uid}: {vercel_result}", exc_info=True)
                    
                    # Note: Session status will be updated to FAILED by generation_worker.py
                    # when it receives the deployment_failed event. This avoids race conditions.
                    
                     # Extract build errors from vercel_result
                    error_logs = None
                    if vercel_result:
                        # First try to get build_errors field
                        error_logs = vercel_result.get("build_errors")
                        
                        # If no build_errors, check error field (from exceptions)
                        if not error_logs and vercel_result.get("error"):
                            error_message = vercel_result.get('error')
                            # Extract just the Build Errors section if it exists
                            if "Build Errors:" in error_message:
                                # Split and get everything after "Build Errors:"
                                error_logs = error_message.split("Build Errors:", 1)[1].strip()
                            else:
                                error_logs = f"Deployment failed: {error_message}"
                        
                        # If still no error logs, create status message
                        if not error_logs:
                            status = vercel_result.get('status', 'UNKNOWN')
                            error_logs = f"Deployment failed with status: {status}"
                    else:
                        error_logs = "Deployment failed: No result returned"

                    logger.error(f"   Error logs ({len(error_logs)} chars): {error_logs[:500]}...")
                    
                    # Send detailed failure event with actual build errors
                    failure_event = {
                        "event": "deployment_failed", 
                        "data": {
                            "error_logs": error_logs,
                            "is_done": True,  # Signal frontend to clear stream lock
                            "project_uid": project_uid
                        }
                    }
                    yield f"data: {json.dumps(failure_event)}\n\n"
            else:
                logger.error(f"❌ Deployment failed: No project Path for {project_uid}", exc_info=True)
                
                # Note: Session status will be updated to FAILED by generation_worker.py
                # when it receives the deployment_failed event
                
                # Send generic failure event for missing project path
                failure_event = {
                    "event": "deployment_failed",
                    "data": {
                        "error_logs": "Deployment failed: No project path available",
                        "is_done": True,  # Signal frontend to clear stream lock
                        "project_uid": project_uid
                    }
                }
                yield f"data: {json.dumps(failure_event)}\n\n"

            # Update the project table with preview URL if deployment successful
            if project_uid and project_path and app_url:
                try:
                    logger.info(f"Updating project {project_uid} with preview URL")
                                        
                    # Configure session to prevent expiration issues
                    db.expire_on_commit = False
                    
                    # Get project ID (should be available from earlier in the flow)
                    if not project:
                        logger.error(f"❌ Project object not available for {project_uid}")
                        raise ValueError(f"Project object not available for {project_uid}")
                    
                    proj_id = project.id
                    
                    # Re-query project by ID to get fresh instance after long async operations
                    fresh_project = db.query(Project).filter(Project.id == proj_id).first()
                    if not fresh_project:
                        logger.error(f"❌ Project not found when re-querying by ID {proj_id}")
                        raise ValueError(f"Project not found for ID {proj_id}")
                    
                    # Update preview URL and deployment status
                    deployment = db.query(Deployment).filter(Deployment.project_id == proj_id).first()
                    if vercel_result and vercel_result['status'] == 'READY':
                        fresh_project.preview_url = app_url
                        if deployment:
                            deployment.status = DeploymentStatus.DEPLOYED
                            deployment.deployed_url = app_url
                        logger.info(f"✅ Updated project {project_uid} with preview URL: {app_url}")
                    else:
                        if deployment:
                            deployment.status = DeploymentStatus.FAILED
                            
                    db.commit()
                    logger.info(f"✅ Project update committed successfully")

                except Exception as e:
                    logger.error(f"Failed to update project for preview URL update: {e}", exc_info=True)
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
            
            # Send complete event as absolute final event
            complete_event = {
                "event": "complete",
                "data": {
                    "message": "Generation flow complete",
                    "project_uid": project_uid
                }
            }
            logger.info("✅ Complete event sent (final)")
            yield f"data: {json.dumps(complete_event)}\n\n"
    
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
                logger.error(f"❌ Screenshot failed for project {project_uid}: {screenshot_result.get('error', 'Unknown error')}", exc_info=True)
                
        except Exception as e:
            logger.error(f"❌ Background screenshot process failed for project {project_uid}: {e}", exc_info=True)
    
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