from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
from app.core.security import verify_token
from ..services.model_service import model_service
from ..schemas.generate import GenerateRequest, GenerateResponse, AvailableModelsResponse
from typing import AsyncGenerator
import json
import asyncio
import logging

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
    """Ultra-efficient parser inspired by bolt.diy's approach"""
    
    def __init__(self):
        self.accumulated = ""
        self.sections_found = set()
        self.section_boundaries = {
            "THOUGHT:": "thought",
            "REASONING:": "reasoning", 
            "```html": "code"
        }
    
    def process_token(self, token: str):
        """Process single token with minimal overhead"""
        self.accumulated += token
        events = []
        
        # Check for new section markers (only once per section)
        for marker, section_type in self.section_boundaries.items():
            if marker in self.accumulated and section_type not in self.sections_found:
                self.sections_found.add(section_type)
                events.append({
                    "type": "section_detected",
                    "section": section_type,
                    "marker": marker
                })
        
        return events
    
    def extract_final_sections(self):
        """Extract all sections at once when complete"""
        content = self.accumulated
        
        # Extract thought
        thought = ""
        if "THOUGHT:" in content:
            start = content.find("THOUGHT:") + 8
            end = content.find("REASONING:", start) if "REASONING:" in content else content.find("```", start)
            thought = content[start:end].strip() if end > start else content[start:].strip()
        
        # Extract reasoning  
        reasoning = ""
        if "REASONING:" in content:
            start = content.find("REASONING:") + 10
            end = content.find("```", start)
            reasoning = content[start:end].strip() if end > start else content[start:].strip()
        
        # Extract and clean code
        code = ""
        if "```html" in content:
            start = content.find("```html") + 7
            end = content.rfind("```")
            code = content[start:end].strip() if end > start else content[start:].strip()
        elif "```" in content:
            start = content.find("```") + 3
            end = content.rfind("```") 
            code = content[start:end].strip() if end > start else content[start:].strip()
        
        return {
            "thought": thought,
            "reasoning": reasoning,
            "code": code,
            "sections_detected": list(self.sections_found)
        }

async def generate_sse_events(prompt: str, user_id: str, model: str = "claude") -> AsyncGenerator[str, None]:
    """Bolt.diy inspired efficient streaming with minimal parsing overhead"""
    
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
                    # Process token with minimal overhead
                    section_events = parser.process_token(event["content"])
                    
                    # Stream token immediately
                    yield f"data: {json.dumps(event)}\n\n"
                    
                    # Stream section detection events
                    for section_event in section_events:
                        yield f"data: {json.dumps(section_event)}\n\n"
                
                elif event["type"] == "done":
                    # Extract all sections efficiently at the end
                    final_content = parser.extract_final_sections()
                    
                    # Send complete content
                    yield f"data: {json.dumps({'type': 'content_complete', 'data': final_content})}\n\n"
                    
                    # Send generation summary
                    yield f"data: {json.dumps({'type': 'generation_complete', 'model': model, 'sections': final_content['sections_detected']})}\n\n"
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
        
        # Log generation start
        logger.info(f"Stream started: {current_user.get('username')} | {request.model} | {len(request.prompt)} chars")
        
        return StreamingResponse(
            generate_sse_events(request.prompt.strip(), current_user.get("user_id"), request.model.lower()),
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