from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, StreamingResponse
from app.core.security import verify_token
from ..services.model_service import model_service
from ..schemas.generate import GenerateRequest, GenerateResponse, AvailableModelsResponse
from typing import AsyncGenerator
import json
import asyncio
import logging
from pathlib import Path

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from langchain_core.callbacks import AsyncCallbackHandler  # Fixed import - use langchain_core

from ..services.stream_parser_service import StreamParser
from ..services.file_manager_service import FileManager
from app.utils.prompt import SystemPrompts 
from app.core.exceptions import AppException

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Generation"])


@router.post("/generate", response_model=GenerateResponse)
async def generate_website(
    request: GenerateRequest,
    current_user: dict = Depends(verify_token)
):
    """
    Generate website content using AI models.
    
    - **prompt**: Description of the website to generate
    - **model**: AI model to use (openai, claude)
    - **use_fallback**: Whether to use fallback models if primary fails
    """
    logger.info(f"User {current_user['username']} requesting website generation with {request.model}")
    
    response = await model_service.generate_website(request)
    
    if not response.success:
        logger.error(f"Generation failed for user {current_user['username']}: {response.message}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=response.message
        )
    
    logger.info(f"Successfully generated website for user {current_user['username']} using {response.model_used}")
    return response


@router.get("/models", response_model=AvailableModelsResponse)
async def get_available_models(current_user: dict = Depends(verify_token)):
    """Get list of available AI models."""
    logger.info(f"User {current_user['username']} requesting available models")
    return await model_service.get_available_models()


@router.post("/preview", response_class=HTMLResponse)
async def preview_website(
    request: GenerateRequest,
    current_user: dict = Depends(verify_token)
):
    """
    Generate and preview website content directly as HTML.
    """
    logger.info(f"User {current_user['username']} requesting website preview")
    
    response = await model_service.generate_website(request)
    
    if not response.success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=response.message
        )
    
    # Use the content field for HTML response (not code)
    return HTMLResponse(content=response.content)


class StreamCallbackHandler(AsyncCallbackHandler):
    """Async callback handler for streaming LLM responses"""
    
    def __init__(self, queue: asyncio.Queue, parser: StreamParser):
        self.queue = queue
        self.parser = parser
    
    async def on_llm_new_token(self, token: str, **kwargs) -> None:
        """Handle new token from LLM"""
        section, parsed_output = self.parser.parse_chunk(token)
        await self.queue.put(parsed_output)
    
    async def on_llm_error(self, error: Exception, **kwargs) -> None:
        """Handle LLM errors"""
        await self.queue.put({"type": "error", "content": str(error)})
    
    async def on_llm_end(self, response, **kwargs) -> None:
        """Handle end of LLM response"""
        await self.queue.put({"type": "end", "content": "Generation complete"})

async def generate_sse_events(prompt: str, user_id: str, model: str = "claude") -> AsyncGenerator[str, None]:
    """Generate Server-Sent Events for streaming response"""
    
    # Initialize components
    parser = StreamParser()
    file_manager = FileManager()
    queue = asyncio.Queue()
    
    try:
        # Prepare the full prompt with system instructions
        full_prompt = SystemPrompts.get_frontend_prompt(prompt)
        
        # Initialize LLM with streaming based on model choice
        if model.lower() == "claude":
            llm = ChatAnthropic(
                model="claude-sonnet-4-20250514",
                temperature=0.3,
                streaming=True,
                max_tokens=30000,
                callbacks=[StreamCallbackHandler(queue, parser)]
            )
        else:
            # Add other model configurations as needed
            raise ValueError(f"Unsupported model: {model}")
        
        # Start LLM generation in background with full prompt
        task = asyncio.create_task(
            llm.ainvoke([HumanMessage(content=full_prompt)])
        )
        
        # Stream events to client
        while True:
            try:
                # Wait for next event with timeout
                event = await asyncio.wait_for(queue.get(), timeout=0.5)
                
                # Send parsed content first
                yield f"data: {json.dumps(event)}\n\n"
                
                # Check for specific event types
                if event.get("type") == "end":
                    # Save files when generation is complete
                    artifacts = parser.get_artifacts()
                    logger.info(f"Artifacts to save: {artifacts}")  # Debug log
                    if artifacts:
                        save_result = file_manager.save_artifacts(artifacts, f"user_{user_id}_project")
                        logger.info(f"Save result: {save_result}")  # Debug log
                        yield f"data: {json.dumps({'type': 'files_saved', 'data': save_result})}\n\n"
                        
                        # Log where files were saved
                        logger.info(f"Files saved to: {save_result['project_path']}", extra={
                            "user_id": user_id,
                            "project_path": save_result['project_path'],
                            "files_count": save_result['files_saved']
                        })
                    
                    # Send summary
                    summary = parser.get_summary()
                    yield f"data: {json.dumps({'type': 'summary', 'data': summary})}\n\n"
                    break
                
                elif event.get("type") == "error":
                    break
                
            except asyncio.TimeoutError:
                # Check if task is done
                if task.done():
                    # Final check for any remaining artifacts
                    artifacts = parser.get_artifacts()
                    if artifacts:
                        save_result = file_manager.save_artifacts(artifacts, f"user_{user_id}_project")
                        yield f"data: {json.dumps({'type': 'files_saved', 'data': save_result})}\n\n"
                        logger.info(f"Files saved to: {save_result['project_path']}")
                    break
                continue
        
        # Ensure task completes
        await task
        
    except Exception as e:
        logger.error(f"Streaming generation error: {str(e)}", exc_info=True)
        yield f"data: {json.dumps({'type': 'error', 'content': str(e)})}\n\n"
    
    finally:
        yield "data: [DONE]\n\n"

@router.post("/generate/stream")
async def generate_website_stream(
    request: Request,
    current_user: dict = Depends(verify_token)  # Changed to use verify_token
):
    """Stream website generation with real-time updates"""
    
    # Parse request body
    try:
        body = await request.json()
        prompt = body.get("prompt", "")
        model = body.get("model", "claude")
    except:
        raise AppException(
            status_code=400,
            detail="Invalid request body",
            error_code="INVALID_INPUT"
        )
    
    if not prompt:
        raise AppException(
            status_code=400,
            detail="Prompt is required",
            error_code="INVALID_INPUT"
        )
    
    # Log request
    logger.info(
        f"User {current_user.get('username')} starting streaming generation with {model}",
        extra={
            "user_id": current_user.get("user_id"), 
            "prompt_length": len(prompt),
            "model": model
        }
    )
    
    # Create SSE response
    return StreamingResponse(
        generate_sse_events(prompt, current_user.get("user_id"), model),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable Nginx buffering
        }
    )

@router.get("/projects/{project_id}/files")
async def get_project_files(
    project_id: str,
    current_user: dict = Depends(verify_token)  # Changed to use verify_token
):
    """Get files for a specific project"""
    
    file_manager = FileManager()
    files = file_manager.get_project_files(project_id)
    
    if not files:
        raise AppException(
            status_code=404,
            detail="Project not found",
            error_code="PROJECT_NOT_FOUND"
        )
    
    return {"project_id": project_id, "files": files}

@router.get("/preview/{project_id}")
async def get_project_preview(
    project_id: str,
    current_user: dict = Depends(verify_token)
):
    """
    Get preview URL for a generated project.
    """
    base_path = Path("generated_sites")
    project_dir = None

    for path in base_path.iterdir():
        if project_id in path.name:
            project_dir = path
            break

    if not project_dir or not project_dir.exists():
        raise AppException(
            status_code=404,
            detail="Project not found",
            error_code="PROJECT_NOT_FOUND"
        )

    preview_url = f"/preview/{project_dir.name}/static/index.html"
    direct_link = f"http://localhost:8000{preview_url}"

    file_manager = FileManager()
    files = file_manager.get_project_files(project_id)

    return {
        "project_id": project_id,
        "preview_url": preview_url,
        "direct_link": direct_link,
        "files": files
    }