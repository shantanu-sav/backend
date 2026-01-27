import uuid
import re
from app.schemas.v1.project import ProjectUpdate
from app.schemas.v1.session import SessionStatus
from app.utils.model_manager import ModelManager
from app.prompts.v1.question_prompt import question_prompt
from app.prompts.v1.web_search import web_search
from app.prompts.v1.fallback_business_prompt import fallback_business_prompt
from app.prompts.v1.validation_prompt import validation_prompt
from app.core.exceptions import AppException
from app.services.v1.memory_service import memory_service, MemoryPhase
from app.services.v1.chat_history_service import ChatHistoryService
from scraper.batch_crawler_simple import get_crawler_results_optimized as get_crawler_results
from app.utils.retry_helper import execute_checkpoint_with_retry
import json
import requests
from .cloudinary_service import cloudinary_service
from app.services.v1.ai_log_service import log_ai_api_call
from sqlalchemy.orm import Session
from typing import Optional
import time
import uuid as uuid_module
import asyncio
from app.utils.context_utils import (
    replace_urls_with_cloudinary,
    extract_image_urls,
    extract_crawled_image_urls,
    upload_images_to_cloudinary,
    extract_links,
    clean_json_string,
    fetch_official_site,
    fetch_logo,
    scrape_links,
    download_images_background
)
from app.models.database import get_db
from app.models.project import Project
from app.services.v1.project_service import ProjectService
from app.core.redis_client import redis_client
from app.core.redis_handlers import StreamHandler, HeartbeatHandler
from app.utils.retry_helper import execute_checkpoint_with_retry
from app.utils.resume_helper import resume_from_checkpoint
# logger = logging.getLogger(__name__)

# Configure basic logging to a file
from .context_logging import *
import logging
import ast
logger = get_logger(__name__)  # Use a module-specific logger
logger.info("ContextService module loaded.")

class ContextService:
    def __init__(self):
        self.model_manager = ModelManager()
    
    async def generate_business_context(
        self, 
        user_prompt: str, 
        project_uid: str = None,
        project_id: int = None, 
        user_id: int = None,  # Changed to int for DB compatibility
        workspace_id: int = None,  # Fixed: should be int, not str
        isqa: bool = False,
        questions: str = None,
        db: Optional[Session] = None  # Add db session parameter
    ):
        """
        Generate business context and follow-up questions with streaming events.
        
        Yields:
            SSE events at each processing step
        """
        try:
            # Validate required parameters for context history saves
            if project_id is None:
                logger.error(f"❌ Missing project_id for context save - project_uid: {project_uid}")
            if user_id is None:
                logger.error(f"❌ Missing user_id for context save - project_uid: {project_uid}")
            if workspace_id is None:
                logger.error(f"❌ Missing workspace_id for context save - project_uid: {project_uid}")
            
            if isqa:                
                logger.info(f"💾 Saving QA context - project_uid: {project_uid}, project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}")
                logger.info(f"📊 QA Data Length: {len(questions) if questions else 0} characters")
                logger.info(f"📝 QA Data Preview: {questions[:200] if questions else 'None'}...")
                
                # Using database memory_service singleton
                memory_service.add_conversation_turn(
                    user_message="QA Session Answers",
                    ai_response=questions,
                    project_uid=project_uid,
                    project_id=project_id,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    phase=MemoryPhase.QA
                )
                
                logger.info(f"✅ QA context save completed for project {project_uid}")

                result = {
                    "success": True,
                    "project_uid": project_uid,
                    "questions": {"follow_up_questions": []},
                    "message": "Context and questions generated successfully",
                    "type": "business_context"
                }
                
                yield {
                    "event": "context_complete",
                    "type": "context_complete",
                    "data": result
                }
                return

            
            # Step 0: Validate and get response (combined in one prompt)
            logger.info(f"Validating user prompt: '{user_prompt}'")
            validation_formatted_prompt = validation_prompt.format(user_prompt=user_prompt)
            validation_result, validation_metadata = self.model_manager.query_model_question(
                prompt=validation_formatted_prompt,
                model_type="openai"
            )
            logger.info(f"Validation/Response result: {validation_result}")
            
            # Log the validation AI API call
            if db and user_id:
                log_ai_api_call(
                    db=db,
                    user_id=user_id,
                    ai_provider=validation_metadata.get("provider", "openai"),
                    model=validation_metadata.get("model_name", "gpt-5"),
                    prompt_type="validation",
                    execution_seconds=validation_metadata.get("execution_time", 0.0),
                    input_tokens=validation_metadata.get("input_tokens"),
                    output_tokens=validation_metadata.get("output_tokens"),
                    project_uid=project_uid
                )
            
            # Check if it's a business processing signal or a generated response
            if "PROCEED_WITH_BUSINESS_PROCESSING" in validation_result:
                # Business request - continue with web search
                logger.info(f"Business request detected - proceeding with web search")
            else:
                # Generic message - validation prompt already generated the response
                logger.info(f"Generic message detected - returning generated response immediately")
                
                # Extract text from validation_result if it's a list of message objects
                message_text = validation_result.strip()
                try:
                    # Try to parse if it's a JSON string representation of a list
                    parsed_result = ast.literal_eval(validation_result)
                    if isinstance(parsed_result, list) and len(parsed_result) > 0:
                        if isinstance(parsed_result[0], dict) and 'text' in parsed_result[0]:
                            message_text = parsed_result[0]['text']
                except:
                    # If parsing fails, use the original text
                    pass
                
                # Save generic conversation to chat history
                message_id = f"aimsg_{str(uuid_module.uuid4()).replace('-', '')[:20]}"
                current_timestamp = time.time()
                
                if db and user_id and project_id and workspace_id:
                    asyncio.create_task(
                        ChatHistoryService.save_final_accumulated_data(
                            project_id,
                            user_id,
                            workspace_id,
                            {
                                "chat_history": [
                                    {
                                        "message_id": message_id,
                                        "sender": "user",
                                        "prompt": user_prompt,
                                        "time": current_timestamp
                                    },
                                    {
                                        "message_id": message_id,
                                        "sender": "assistant",
                                        "ai_response": {
                                            "thought": "",
                                            "reasoning": "",
                                            "suggestions": "",
                                            "files": [],
                                            "chat": message_text  # Store the response in chat key
                                        },
                                        "time": current_timestamp
                                    }
                                ]
                            }
                        )
                    )
                    logger.info(f"Saved generic conversation to chat history for project {project_uid}")
                
                yield {
                    "event": "generic_response",
                    "type": "generic_response",
                    "data": {
                        "success": True,
                        "project_uid": project_uid,
                        "questions": {"follow_up_questions": []},
                        "message": message_text,
                        "type": "generic_greeting_response"
                    }
                }
                return
            
            # Step 1: Generate business context (only if validation passed)
            logger.info(f"Business request validated - proceeding with web search")
            formatted_prompt = web_search.format(user_prompt=user_prompt)
            generated_content, metadata = self.model_manager.query_with_web_search(
                prompt=formatted_prompt,
                model_type="openai"
            )
            # logger.info(f"Prompt: {formatted_prompt}")
            logger.info(f"Generated Content: {generated_content}")
            
            # Log the AI API call
            if db and user_id:
                log_ai_api_call(
                    db=db,
                    user_id=user_id,
                    ai_provider=metadata.get("provider", "openai"),
                    model=metadata.get("model_name", "gpt-5"),
                    prompt_type="business_context_generation",
                    execution_seconds=metadata.get("execution_time", 0.0),
                    input_tokens=metadata.get("input_tokens"),
                    output_tokens=metadata.get("output_tokens"),
                    project_uid=project_uid
                )

            # Check if no business data was found
            if (("No official data available online" in generated_content or 
                "no business found" in generated_content.lower()) and
                len(generated_content.strip()) < 50):
                
                logger.info("No business data found, calling OpenAI provider with fallback prompt")
                
                formatted_fallback_prompt = fallback_business_prompt.format(user_prompt=user_prompt)
                
                # Use OpenAI provider directly
                openai_provider = self.model_manager.providers.get("openai")
                if openai_provider and openai_provider.is_available():
                    fallback_result = openai_provider.generate(formatted_fallback_prompt)
                    generated_content = fallback_result.content
                    logger.info(f"Fallback Generated Content: {generated_content}")
                    
                    # Log the fallback AI call
                    if db and user_id:
                        log_ai_api_call(
                            db=db,
                            user_id=user_id,
                            ai_provider="openai",
                            model=fallback_result.model_name,
                            prompt_type="business_context_generation",
                            execution_seconds=fallback_result.execution_time,
                            input_tokens=fallback_result.input_tokens,
                            output_tokens=fallback_result.output_tokens,
                            project_uid=project_uid
                        )
                else:
                    logger.error("OpenAI provider not available for fallback")
                    raise AppException(500, "OpenAI provider not available for fallback", "OPENAI_PROVIDER_ERROR")

            # Extract image URLs from savimg tags
            image_urls = extract_image_urls(generated_content)
            logger.info(f"Extracted Image URLs: {image_urls}")

            fetch_official_site_result = fetch_official_site(generated_content)
            logger.info(f"Official Site: {fetch_official_site_result}")
            if fetch_official_site_result is not None:
                logo_url = fetch_logo(fetch_official_site_result)
                if logo_url:
                    logger.info(f"Logo URL: {logo_url}")
                    generated_content += f"\n- Logo URL: {logo_url}"
                else:
                    logger.warning("No logo URL found")

            yield {
                "event": "web_search_complete",
                "type": "web_search_complete",
                "data": {"message": "Web search completed"}
            }

            #step 1.1 Call scraper to get extra context.
            
            links = extract_links(generated_content)
            logger.info(f"Links: {links}")
            
            # Safely limit to only 5 links for scraping
            if links and isinstance(links, list):
                links_to_scrape = links[:5]
                logger.info(f"Links to scrape (limited to 5): {links_to_scrape}")
                extra_context = await scrape_links(links_to_scrape)
            else:
                logger.info("No valid links found to scrape")
                links_to_scrape = []
                extra_context = {}
            
            logger.info(f"Extra Context: {extra_context}")

            yield {
                "event": "scraping_complete",
                "type": "scraping_complete",
                "data": {"message": "Scraping completed"}
            }

            # # Extract crawled image URLs from extra_context
            # crawled_image_urls = extract_crawled_image_urls(extra_context)
            # logger.info(f"Extracted Crawled Image URLs: {crawled_image_urls}")

            # # 🚀 CLOUDINARY INTEGRATION FLOW
            # logger.info("=" * 60)
            # logger.info("🚀 STARTING CLOUDINARY INTEGRATION FLOW")
            # logger.info("=" * 60)
            
            # # BACKGROUND IMAGE DOWNLOAD (non-blocking)
            # if project_uid and (image_urls or crawled_image_urls):
            #     import asyncio
            #     asyncio.create_task(download_images_background(project_uid, image_urls, crawled_image_urls))
            #     logger.info(f"Started background download of {len(image_urls + crawled_image_urls)} images")
            
            # # Complete Cloudinary flow: Extract → Upload → Get CDN URLs → Create useimg tags
            # cloudinary_useimg_tags = await upload_images_to_cloudinary(image_urls, crawled_image_urls, cloudinary_service, project_uid)
            
            # if cloudinary_useimg_tags:
            #     logger.info("✅ Cloudinary integration completed successfully!")
            # else:
            #     logger.warning("⚠️  No Cloudinary URLs generated (no images uploaded)")
            
            # logger.info("=" * 60)

            # Step 2: Generate follow-up questions
            
            # Build context with original structure but replace URLs
            scraped_context_generated_context = str(generated_content) + "\n" + str(extra_context) + "\n user prompt:" + str(user_prompt)
            
            # # 🔄 Replace old URLs with Cloudinary URLs if available
            # if cloudinary_useimg_tags:
            #     logger.info("🔄 Replacing old image URLs with Cloudinary URLs...")
            #     scraped_context_generated_context = await replace_urls_with_cloudinary(
            #         scraped_context_generated_context, 
            #         image_urls, 
            #         crawled_image_urls, 
            #         cloudinary_useimg_tags
            #     )
            # else:
            #     logger.info("ℹ️  No Cloudinary URLs available for replacement")

            # Store business context in BUSINESS phase (context history is handled automatically)
            business_prompt = user_prompt or "Business context request"
            business_context = scraped_context_generated_context or "No context generated"
            
            logger.info(f"💾 Saving BUSINESS context - project_uid: {project_uid}, project_id: {project_id}, user_id: {user_id}, workspace_id: {workspace_id}")
            logger.info(f"📊 BUSINESS Data Length: {len(business_context) if business_context else 0} characters")
            logger.info(f"📝 BUSINESS Data Preview: {business_context[:200] if business_context else 'None'}...")
            
            # Store business context in BUSINESS phase (context history is handled automatically)
            memory_service.add_conversation_turn(
                user_message=f"Business Context: {business_prompt}",
                ai_response=business_context,
                project_uid=project_uid,
                project_id=project_id,
                user_id=user_id,
                workspace_id=workspace_id,
                phase=MemoryPhase.BUSINESS
            )
            
            logger.info(f"✅ BUSINESS context save completed for project {project_uid}")

            
            formatted_question_prompt = question_prompt.format(business_info=scraped_context_generated_context)
            logger.info(f"Full Prompt.... {formatted_question_prompt}")

            generated_questions, question_metadata = self.model_manager.query_model_question(
            prompt=formatted_question_prompt,
                model_type="openai"
            )
            logger.info(f"Generated Questions (raw): {generated_questions}")
            
            # Log the question generation AI call
            if db and user_id:
                log_ai_api_call(
                    db=db,
                    user_id=user_id,
                    ai_provider=question_metadata.get("provider", "openai"),
                    model=question_metadata.get("model_name", "gpt-4.1"),
                    prompt_type="question_generation",
                    execution_seconds=question_metadata.get("execution_time", 0.0),
                    input_tokens=question_metadata.get("input_tokens"),
                    output_tokens=question_metadata.get("output_tokens"),
                    project_uid=project_uid
                )
            
            cleaned_questions = clean_json_string(generated_questions)
            try:
                parsed_once_questions = json.loads(cleaned_questions)
            except Exception as e:
                logger.error(f"Error parsing generated questions JSON: {e}\nRaw: {generated_questions}\nCleaned: {cleaned_questions}")
                raise AppException(500, f"Failed to parse questions JSON: {str(e)}", "QUESTION_JSON_PARSE_ERROR")

            result = {
                "success": True,
                "project_uid": project_uid,
                "questions": parsed_once_questions,
                "message": "Context and questions generated successfully",
                "type": "business_context"
            }
            
            yield {
                "event": "questions_complete",
                "type": "questions_complete",
                "data": result
            }
            yield {
                "event": "context_complete",
                "type": "context_complete",
                "data": {
                    "success": True,
                    "project_uid": project_uid,
                    "message": "Context generation completed"
                }
            }
            
        except Exception as e:
            logger.error(f"Error generating business context: {e}", exc_info=True)
            yield {
                "event": "error",
                "type": "error",
                "data": {
                    "success": False,
                    "message": f"Failed: {str(e)}",
                    "error": True
                }
            }


    async def generate_questions_operation(self,formatted_question_prompt: str):
                """Wrapper for questions generation with retry support"""
                generated_questions = self.model_manager.query_model_question(
                    prompt=formatted_question_prompt,
                    model_type="openai"
                )
                logger.info(f"Generated Questions (raw): {generated_questions}")
                cleaned_questions = clean_json_string(generated_questions)
                try:
                    parsed_questions = json.loads(cleaned_questions)
                    return parsed_questions
                except Exception as e:
                    logger.error(f"Error parsing generated questions JSON: {e}\nRaw: {generated_questions}\nCleaned: {cleaned_questions}")
                    raise AppException(500, f"Failed to parse questions JSON: {str(e)}", "QUESTION_JSON_PARSE_ERROR")

    def _clean_json_string(self, json_str: str) -> str:
        """Clean and fix common JSON formatting issues"""
        try:
            # Remove any markdown code block markers and triple backticks
            json_str = re.sub(r'```json\s*', '', json_str)
            json_str = re.sub(r'```', '', json_str)
            # Remove any extra whitespace
            json_str = json_str.strip()
            # Remove any non-JSON content before/after the JSON block
            # Find first '{' or '[' and last '}' or ']'
            start = min(
                [json_str.find('{') if '{' in json_str else float('inf'),
                 json_str.find('[') if '[' in json_str else float('inf')]
            )
            end = max(
                [json_str.rfind('}') if '}' in json_str else -1,
                 json_str.rfind(']') if ']' in json_str else -1]
            )
            if start != float('inf') and end != -1:
                json_str = json_str[start:end+1]
            # Try to fix unterminated strings by finding unclosed quotes
            if json_str.count('"') % 2 != 0:
                json_str += '"'
            return json_str
        except Exception as e:
            logger.error(f"Error cleaning JSON string: {e}")
            return json_str
        
    def _extract_links(self, generated_content: str) -> list:
        """Extract links from the generated content"""
        #get al links from string called generated_content
        links = re.findall(r'(https?://[^\s]+)', generated_content)
        links = list(set(links))
        logger.info(f"Extracted links: {links} {len(links)}")
        return links

    async def _scrape_links(self, links: list) -> dict:
        """Scrape additional information from the extracted links"""
        # Dummy implementation - replace with actual scraping logic
        results = await get_crawler_results(links, max_concurrent=3,timeout=30, max_pages=1)
        logger.info(f"Scraped results: {results}")
        return results
    

    def fetch_official_site(self, generated_content):
        """Extract official website URL from generated content"""
        try:
            # Use the working regex pattern provided by user
            pattern = r"Official Website URL:\s*(https?://[^\s\\]+)"
            match = re.search(pattern, generated_content, re.IGNORECASE | re.MULTILINE)
            
            if match:
                official_url = match.group(1)
                logger.info(f"Extracted official URL: {official_url}")
                return official_url
            else:
                logger.warning(f"No official website URL found in content. Content preview: {generated_content[:500]}...")
                return None

        except Exception as e:
            logger.error(f"Error extracting official site URL: {e}")
            return None        
    
    def fetch_logo(self, url: str):
        """Fetch logo URL using Google favicon service, fallback to Clearbit if not available"""
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            domain = parsed.netloc or parsed.path
            if domain.startswith('www.'):
                domain = domain[4:]
            # Google favicon service
            google_favicon_url = f"https://t2.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=https://{domain}/&size=128"
            logger.info(f"Using Google favicon: {google_favicon_url}")
            response = requests.head(google_favicon_url, timeout=5, headers={"User-Agent": "Mozilla/5.0"})
            if response.status_code == 200:
                logger.info(f"Found Google favicon: {google_favicon_url}")
                return google_favicon_url
            # Fallback to Clearbit
            clearbit_url = f"https://logo.clearbit.com/{domain}"
            logger.info(f"Using Clearbit logo: {clearbit_url}")
            response = requests.head(clearbit_url, timeout=5, headers={"User-Agent": "Mozilla/5.0"})
            if response.status_code == 200:
                logger.info(f"Found Clearbit logo: {clearbit_url}")
                return clearbit_url
            else:
                logger.warning(f"No logo found for: {domain}")
                return None
        except Exception as e:
            logger.error(f"Error getting logo for {url}: {e}")
            return None

    def get_project_context(self, project_uid: str, phase: str) -> str:
        """Get context for specific phase"""
        try:
            return memory_service.get_phase_memory(project_uid, phase)
        except Exception as e:
            logger.error(f"Error getting project context: {e}")
            return ""
    
    @staticmethod
    async def stream_from_redis(
        project_uid: str,
        user_id: int,
        last_event_id: str = None
    ):
        """
        Stream context generation events from Redis.
        
        Args:
            project_uid: Project UID
            user_id: User ID for ownership verification
            last_event_id: Last received event ID for resume
            
        Yields:
            SSE formatted events
        """
        from app.core.redis_client import get_redis
        from app.services.v1.session_service import SessionService
        import asyncio
        
        redis = await get_redis()
        session_id = f"context_{project_uid}"
        
        try:
            # Send connection acknowledgment
            yield f"id: 0-0\nevent: connected\ndata: {json.dumps({'message': 'Connected', 'project_uid': project_uid})}\n\n"
            
            # Verify session ownership
            session = await SessionService.get_session(session_id)
            if not session or session.user_id != user_id:
                yield f"data: {json.dumps({'event': 'error', 'data': {'message': 'Unauthorized'}})}\n\n"
                return
            
            # Send status
            yield f"id: status\nevent: status\ndata: {json.dumps({'status': session.status.value, 'progress': session.progress})}\n\n"
            
            # Initialize handlers
            stream_handler = StreamHandler(redis_client)
            heartbeat_handler = HeartbeatHandler(interval=15)
            
            # Replay from Stream if resuming
            if last_event_id:
                try:
                    events = await stream_handler.read_events(
                        session_id=session_id,
                        last_event_id=last_event_id,
                        count=1000
                    )
                    
                    for event_id, event_data in events:
                        yield f"id: {event_id}\nevent: {event_data['type']}\ndata: {json.dumps(event_data['data'])}\n\n"
                    
                    if events:
                        logger.info(f"♻️ Replayed {len(events)} events from {last_event_id} for {session_id}")
                    else:
                        logger.info(f"ℹ️ No new events to replay after {last_event_id} for {session_id}")
                except Exception as e:
                    logger.error(f"Replay error: {e}")
                
                # Check if session is already complete after replay
                session = await SessionService.get_session(session_id)
                if session and session.status in [SessionStatus.COMPLETED, SessionStatus.FAILED, SessionStatus.STOPPED]:
                    logger.info(f"🏁 Session {session_id} is in terminal state: {session.status.value} - exiting stream")
                    return
            
            # Subscribe to live events
            pubsub = redis.pubsub()
            await pubsub.subscribe(f"events:{session_id}")
            
            try:
                while True:
                    # Send heartbeat if needed
                    if heartbeat_handler.should_send_heartbeat():
                        yield heartbeat_handler.get_heartbeat_sse()
                    
                    try:
                        message = await asyncio.wait_for(
                            pubsub.get_message(ignore_subscribe_messages=True),
                            timeout=0.5
                        )
                    except asyncio.TimeoutError:
                        # No message, continue to next iteration (will check heartbeat)
                        continue
                    
                    if message and message["type"] == "message":
                        event_data = json.loads(message["data"])
                        event_id = event_data.get("id", "0-0")
                        event_type = event_data.get("type", "unknown")
                        event_payload = event_data.get("data", {})
                        
                        yield f"id: {event_id}\nevent: {event_type}\ndata: {json.dumps(event_payload)}\n\n"
                        
                        if event_type in ["context_complete", "error", "stopped", "generic_response"]:
                            break
            finally:
                await pubsub.unsubscribe(f"events:{session_id}")
                await pubsub.close()
                
        except Exception as e:
            logger.error(f"Stream error for {session_id}: {e}", exc_info=True)
            yield f"data: {json.dumps({'event': 'error', 'data': {'message': str(e)}})}\n\n"

# Create singleton instance
context_service = ContextService()