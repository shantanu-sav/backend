from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
from app.core.security import verify_token
from ..services.model_service import model_service
from ..schemas.generate import GenerateRequest, GenerateResponse, AvailableModelsResponse
from typing import AsyncGenerator
import json
import asyncio
import logging
import os
from pathlib import Path

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from langchain_core.callbacks import AsyncCallbackHandler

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

class StreamingContentParser:
    """Ultra-efficient parser for streaming thought and reasoning only"""
    
    def __init__(self):
        self.accumulated = ""
        self.sections_found = set()
        self.last_thought_sent = 0
        self.last_reasoning_sent = 0
        self.last_suggestions_sent = 0
        self.section_boundaries = {
            "THOUGHT:": "thought",
            "REASONING:": "reasoning",
            "SUGGESTIONS:": "suggestions"
        }
    
    def process_token(self, token: str):
        """Process single token and extract incremental content"""
        self.accumulated += token
        events = []
        
        # Check for new section markers
        for marker, section_type in self.section_boundaries.items():
            if marker in self.accumulated and section_type not in self.sections_found:
                self.sections_found.add(section_type)
                events.append({
                    "type": "section_detected",
                    "section": section_type,
                    "marker": marker
                })
        
        # Extract and stream incremental thought content (stop before savArtifact)
        if "THOUGHT:" in self.accumulated:
            thought_start = self.accumulated.find("THOUGHT:") + 8
            reasoning_pos = self.accumulated.find("REASONING:")
            artifact_pos = self.accumulated.find("<savArtifact")
            
            # Stop at reasoning or artifact, whichever comes first
            thought_end = min(filter(lambda x: x > -1, [
                reasoning_pos if reasoning_pos > -1 else len(self.accumulated),
                artifact_pos if artifact_pos > -1 else len(self.accumulated)
            ]))
            
            current_thought = self.accumulated[thought_start:thought_end].strip()
            if len(current_thought) > self.last_thought_sent:
                new_content = current_thought[self.last_thought_sent:]
                if new_content.strip():
                    events.append({
                        "type": "thought_chunk",
                        "content": new_content,
                        "full_content": current_thought
                    })
                    self.last_thought_sent = len(current_thought)
        
        # Extract and stream incremental reasoning content (stop before savArtifact)
        if "REASONING:" in self.accumulated:
            reasoning_start = self.accumulated.find("REASONING:") + 10
            artifact_pos = self.accumulated.find("<savArtifact", reasoning_start)
            reasoning_end = artifact_pos if artifact_pos > -1 else len(self.accumulated)
            
            current_reasoning = self.accumulated[reasoning_start:reasoning_end].strip()
            if len(current_reasoning) > self.last_reasoning_sent:
                new_content = current_reasoning[self.last_reasoning_sent:]
                if new_content.strip() and not new_content.startswith("<"):  # Skip HTML artifacts
                    events.append({
                        "type": "reasoning_chunk", 
                        "content": new_content,
                        "full_content": current_reasoning
                    })
                    self.last_reasoning_sent = len(current_reasoning)
        
        # Extract and stream incremental suggestions content (after artifacts)
        if "SUGGESTIONS:" in self.accumulated:
            suggestions_start = self.accumulated.find("SUGGESTIONS:") + 12
            current_suggestions = self.accumulated[suggestions_start:].strip()
            if len(current_suggestions) > self.last_suggestions_sent:
                new_content = current_suggestions[self.last_suggestions_sent:]
                if new_content.strip():
                    events.append({
                        "type": "suggestions_chunk",
                        "content": new_content,
                        "full_content": current_suggestions
                    })
                    self.last_suggestions_sent = len(current_suggestions)
        
        return events
    
    def extract_final_sections(self):
        """Extract final thought, reasoning and code from savArtifact"""
        content = self.accumulated
        
        # Extract thought
        thought = ""
        if "THOUGHT:" in content:
            start = content.find("THOUGHT:") + 8
            reasoning_pos = content.find("REASONING:", start)
            artifact_pos = content.find("<savArtifact", start)
            end = min(filter(lambda x: x > -1, [
                reasoning_pos if reasoning_pos > -1 else len(content),
                artifact_pos if artifact_pos > -1 else len(content)
            ]))
            thought = content[start:end].strip() if end > start else content[start:].strip()
        
        # Extract reasoning  
        reasoning = ""
        if "REASONING:" in content:
            start = content.find("REASONING:") + 10
            artifact_pos = content.find("<savArtifact", start)
            end = artifact_pos if artifact_pos > -1 else len(content)
            reasoning = content[start:end].strip() if end > start else content[start:].strip()
        
        # Extract code from savArtifact tags
        code = ""
        if "<savArtifact" in content and "</savArtifact>" in content:
            artifact_start = content.find("<savArtifact")
            artifact_end = content.find("</savArtifact>") + len("</savArtifact>")
            artifact_content = content[artifact_start:artifact_end]
            
            # Extract HTML from savAction with filePath="/static/index.html"
            if 'filePath="/static/index.html"' in artifact_content:
                action_start = artifact_content.find('filePath="/static/index.html"')
                action_start = artifact_content.find('>', action_start) + 1
                action_end = artifact_content.find('</savAction>', action_start)
                if action_end > action_start:
                    code = artifact_content[action_start:action_end].strip()
        
        # Extract suggestions
        suggestions = ""
        if "SUGGESTIONS:" in content:
            start = content.find("SUGGESTIONS:") + 12
            suggestions = content[start:].strip()

        return {
            "thought": thought,
            "reasoning": reasoning,
            "suggestions": suggestions,
            "code": code  # Only for internal saving
        }

async def generate_sse_events(prompt: str, user_id: str, model: str = "claude", project_id: str = None) -> AsyncGenerator[str, None]:
    """Stream thought and reasoning incrementally, save code separately"""
    
    queue = asyncio.Queue()
    parser = StreamingContentParser()
    
    try:
        full_prompt = SystemPrompts.get_frontend_prompt(prompt)
        
        # Initialize LLM
        if model.lower() == "claude":
            llm = ChatAnthropic(
                model="claude-sonnet-4-20250514",
                temperature=0.3,
                streaming=True,
                max_tokens=30000,
                callbacks=[StreamCallbackHandler(queue)]
            )
        else:
            raise ValueError(f"Model {model} not supported")
        
        # Start generation task
        generation_task = asyncio.create_task(
            llm.ainvoke([HumanMessage(content=full_prompt)])
        )
        
        # Efficient streaming loop
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.8)
                
                if event["type"] == "token":
                    # Process token and get incremental updates
                    section_events = parser.process_token(event["content"])
                    
                    # Stream all events (section detection + incremental content)
                    for section_event in section_events:
                        yield f"data: {json.dumps(section_event)}\n\n"
                
                elif event["type"] == "done":
                    # Extract final content
                    final_content = parser.extract_final_sections()
                    
                    # Send final complete thought and reasoning (no code)
                    stream_data = {
                        "thought": final_content["thought"],
                        "reasoning": final_content["reasoning"]
                    }
                    yield f"data: {json.dumps({'type': 'content_complete', 'data': stream_data})}\n\n"
                    
                    # Save HTML code to static directory (backend only)
                    if final_content["code"] and project_id:
                        try:
                            static_dir = Path("app/static") / project_id
                            static_dir.mkdir(parents=True, exist_ok=True)
                            
                            html_file = static_dir / "index.html"
                            html_file.write_text(final_content["code"], encoding="utf-8")
                            
                            logger.info(f"HTML saved: {html_file}")
                            yield f"data: {json.dumps({'type': 'file_saved', 'path': str(html_file)})}\n\n"
                        except Exception as e:
                            logger.error(f"Failed to save HTML: {e}")
                            yield f"data: {json.dumps({'type': 'save_error', 'message': str(e)})}\n\n"
                    
                    # Send generation summary
                    yield f"data: {json.dumps({'type': 'generation_complete', 'model': model})}\n\n"
                    break
                
                elif event["type"] == "error":
                    yield f"data: {json.dumps(event)}\n\n"
                    break
                    
            except asyncio.TimeoutError:
                if generation_task.done():
                    break
                continue
        
        await generation_task
        
    except Exception as e:
        logger.error(f"Stream generation failed: {e}")
        yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
    
    finally:
        yield "data: [DONE]\n\n"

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