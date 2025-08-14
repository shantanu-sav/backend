from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
from app.core.security import verify_token
from app.utils.model_manager import ModelManager
from ..services.model_service import model_service
from ..schemas.generate import (
    GenerateRequest,
    GenerateResponse,
    AvailableModelsResponse,
)
from typing import AsyncGenerator
import json
import asyncio
import logging
from pathlib import Path

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from langchain_core.callbacks import AsyncCallbackHandler

from app.utils.prompt import SystemPrompts 
from app.core.exceptions import AppException
from ..services.stream_parser_service import StreamingContentParser

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Generation"])

# Initialize model manager instead of model_service
model_manager = ModelManager()


@router.post("/generate", response_model=GenerateResponse)
async def generate_website(
    request: GenerateRequest, current_user: dict = Depends(verify_token)
):
    """
    Generate website content using AI models.

    - **prompt**: Description of the website to generate
    - **model**: AI model to use (openai, claude)
    - **use_fallback**: Whether to use fallback models if primary fails
    """
    logger.info(
        f"User {current_user['username']} requesting website generation with {request.model}"
    )

    response = await model_service.generate_website(request)

    if not response.success:
        logger.error(
            f"Generation failed for user {current_user['username']}: {response.message}"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    logger.info(
        f"Successfully generated website for user {current_user['username']} using {response.model_used}"
    )
    return response


@router.get("/models", response_model=AvailableModelsResponse)
async def get_available_models(current_user: dict = Depends(verify_token)):
    """Get list of available AI models."""
    logger.info(
        "Available models requested", extra={"user_id": current_user["username"]}
    )

    # Use model_manager instead of model_service
    available_list = model_manager.get_available_models()
    current_fallback = None

    # Based on your model_manager.py: OpenAI is hardcoded as first fallback
    if "claude" in available_list and "openai" in available_list:
        current_fallback = "openai"
    elif "claude" not in available_list and "openai" in available_list:
        current_fallback = None  # No fallback when OpenAI is primary

    model_response = AvailableModelsResponse(
        available_models=available_list,
        total_count=len(available_list),
        model_info={"primary": "claude", "current_fallback": current_fallback},
    )

    return model_response


@router.post("/preview", response_class=HTMLResponse)
async def preview_website(
    request: GenerateRequest, current_user: dict = Depends(verify_token)
):
    """
    Generate and preview website content directly as HTML.
    """
    logger.info(f"User {current_user['username']} requesting website preview")

    response = await model_service.generate_website(request)

    if not response.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=response.message
        )

    # Use the content field for HTML response (not code)
    return HTMLResponse(content=response.content)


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

async def generate_sse_events(prompt: str, user_id: str, model: str = "claude", project_id: str = None) -> AsyncGenerator[str, None]:
    """Generic streaming with message_id and is_done format"""
    
    queue = asyncio.Queue()
    parser = StreamingContentParser()
    
    try:
        full_prompt = SystemPrompts.get_system_prompt(prompt)
        logger.info(f"🚀 Starting generation for project {project_id}")
        
        # Initialize LLM with streaming
        if model.lower() == "claude":
            llm = ChatAnthropic(
                model="claude-sonnet-4-20250514",
                temperature=0.4,
                streaming=True,
                max_tokens=60000,
                callbacks=[SSECallbackHandler(queue)]
            )
        else:
            raise ValueError(f"Model {model} not supported")
        
        # Start generation
        generation_task = asyncio.create_task(
            llm.ainvoke([HumanMessage(content=full_prompt)])
        )
        
        # Generic streaming loop
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=1.0)
                
                if event["type"] == "token":
                    # Process each token and stream updates
                    parser_events = parser.process_token(event["content"])
                    
                    # Stream all events in SSE format
                    for parser_event in parser_events:
                        yield f"data: {json.dumps(parser_event)}\n\n"
                
                elif event["type"] == "done":
                    # Generation complete - save files silently
                    final_result = parser.get_final_result()
                    
                    logger.info("✅ Generation complete - processing artifacts")
                    
                    # Save artifact files to project folder (not streamed)
                    files_saved = 0
                    if final_result['artifact'] and project_id:
                        logger.info(f"💾 Saving {len(final_result['artifact'])} files")
                        await _save_artifact_files(final_result['artifact'], project_id)
                        files_saved = len(final_result['artifact'])
                    
                    # Send final completion event
                    completion_event = parser.get_completion_event(project_id, files_saved)
                    yield f"data: {json.dumps(completion_event)}\n\n"
                    break
                
                elif event["type"] == "error":
                    logger.error(f"❌ Generation error: {event}")
                    error_event = {
                        "event": "error",
                        "data": {
                            "message_id": parser.message_id,
                            "content": f"Error: {event['content']}",
                            "is_done": True,
                            "error": True
                        }
                    }
                    yield f"data: {json.dumps(error_event)}\n\n"
                    break
                    
            except asyncio.TimeoutError:
                if generation_task.done():
                    break
                continue
        
        await generation_task
        
    except Exception as e:
        logger.error(f"💥 Stream generation failed: {e}")
        error_event = {
            "event": "error",
            "data": {
                "message_id": getattr(parser, 'message_id', 'unknown'),
                "content": f"Generation failed: {str(e)}",
                "is_done": True,
                "error": True
            }
        }
        yield f"data: {json.dumps(error_event)}\n\n"
    
    finally:
        final_done_event = {
            "event": "done",
            "data": {
                "message": "Stream completed"
            }
        }
        yield f"data: {json.dumps(final_done_event)}\n\n"

async def _save_artifact_files(files: dict, project_id: str):
    """Save fullstack application files with proper directory structure"""
    try:
        base_dir = Path("app/static") / project_id
        base_dir.mkdir(parents=True, exist_ok=True)
        
        saved_files = []
        
        logger.info(f"💾 Saving {len(files)} files for project {project_id}")
        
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
                "project_id": project_id,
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
            logger.error(f"❌ No files saved for project {project_id}")
            
    except Exception as e:
        logger.error(f"Failed to save files: {e}")
        raise

@router.post("/generate/stream")
async def generate_website_stream(
    request: GenerateRequest,
    current_user: dict = Depends(verify_token)
):
    """Bolt.diy style efficient streaming endpoint"""
    
    try:
        if not request.prompt.strip():
            raise AppException(400, "Prompt required", "MISSING_PROMPT")
        
        # Generate project ID for this generation
        import uuid
        project_id = str(uuid.uuid4())[:8]
        
        # Log generation start
        logger.info(f"Stream started: {current_user.get('username')} | {request.model} | Project: {project_id}")
        
        return StreamingResponse(
            generate_sse_events(
                request.prompt.strip(), 
                current_user.get("user_id"), 
                request.model.lower(),
                project_id
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": "*"
            }
        )
        
    except Exception as e:
        logger.error(f"Stream request error: {e}")
        raise AppException(400, "Invalid request", "BAD_REQUEST")