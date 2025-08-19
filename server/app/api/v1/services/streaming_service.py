import asyncio
import json
import logging
from pathlib import Path
from typing import AsyncGenerator

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage
from langchain_core.callbacks import AsyncCallbackHandler

from app.utils.prompt import SystemPrompts
from app.utils.model_manager import ModelManager
from deployment.deploy import ReactNodeDeployer
from .stream_parser_service import StreamingContentParser

logger = logging.getLogger(__name__)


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
    """Service for handling streaming generation"""
    
    @staticmethod
    async def generate_sse_events(
        prompt: str, 
        user_id: str, 
        model: str = "claude", 
        project_id: str = None
    ) -> AsyncGenerator[str, None]:
        """Generic streaming with message_id and is_done format"""
        
        queue = asyncio.Queue()
        parser = StreamingContentParser()
        
        # Initialize the deployer with error handling
        try:
            deployer = ReactNodeDeployer()
            logger.info("Deployment manager initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize deployer: {e}")
            deployer = None
        
        try:
            full_prompt = SystemPrompts.get_system_prompt(prompt)
            logger.info(f"🚀 Starting generation for project {project_id}")
            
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
            
            # Start generation
            generation_task = asyncio.create_task(
                llm.ainvoke([HumanMessage(content=full_prompt)])
            )
            project_path = None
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
                            project_path = await StreamingService._save_artifact_files(final_result['artifact'], project_id)
                            files_saved = len(final_result['artifact'])
                        
                        # Send final completion event
                        final_completion_event = parser.get_completion_event(project_id, files_saved)
                        yield f"data: {json.dumps(final_completion_event)}\n\n"

                        #Start deployment Process to fly.io
                        yield f"data: {json.dumps(parser.get_preview_event(project_id, files_saved))}\n\n"

                        logger.info(f"🎉 Started preview for project {project_id} with {files_saved} files")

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
            logger.info("🔚 Stream generation finished")
            logger.info(f"Preview process started for project {project_id}")

            
            if project_path:
                # Save final done event with project path
                result = deployer.deploy(
                        project_path=project_path,
                        app_name=project_id,
                        environment='preview'
                    )

                if result['success']:
                    logger.info(f"✅ Deployment successful for {project_id}")
                    yield f"data: {json.dumps({'event': 'preview_success', 'data': {'project_id': project_id, 'content': result['urls']['app_url']}})}\n\n"
                else:
                    logger.error(f"❌ Deployment failed: {result['error']}")
            final_done_event = {
                "event": "done",
                "data": {
                    "message": "Stream completed"
                }
            }
            yield f"data: {json.dumps(final_done_event)}\n\n"
    
    @staticmethod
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
            return base_dir
        except Exception as e:
            logger.error(f"Failed to save files: {e}")
            raise
