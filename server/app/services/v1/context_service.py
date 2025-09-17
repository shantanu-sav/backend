import uuid
import re
from app.utils.model_manager import ModelManager
from app.prompts.v1.question_prompt import question_prompt
from app.prompts.v1.web_search import web_search
from app.core.exceptions import AppException
from app.services.v1.memory_service import memory_service, MemoryPhase
import json
import requests
from .cloudinary_service import cloudinary_service
from app.utils.context_utils import (
    replace_urls_with_cloudinary,
    extract_image_urls,
    extract_crawled_image_urls,
    upload_images_to_cloudinary,
    extract_links,
    clean_json_string,
    fetch_official_site,
    fetch_logo,
    scrape_links
)
# logger = logging.getLogger(__name__)
import logging

# Configure basic logging to a file
from .context_logging import *
import logging
logger = get_logger(__name__)  # Use a module-specific logger
logger.info("ContextService module loaded.")

class ContextService:
    def __init__(self):
        self.model_manager = ModelManager()
    
    async def generate_business_context(
        self, 
        user_prompt: str, 
        project_id: str = None, 
        user_id: str = None,
        isqa: bool = False,
        questions: str = None
    ) -> dict:
        """Generate business context and follow-up questions"""
        try:
            # Generate project ID
            final_project_id = project_id or str(uuid.uuid4())[:8]


            if isqa:
                # Store QA answers in QA phase
                memory_service.add_conversation_turn(
                    session_id=None,
                    user_message="QA Session Answers",
                    ai_response=questions,
                    project_id=final_project_id,
                    phase=MemoryPhase.QA
                )

                return {
                    "success": True,
                    "project_id": final_project_id,
                    "questions": {"follow_up_questions": []},
                    "message": "Context and questions generated successfully",
                    "type": "business_context"
                }

            
            # Step 1: Generate business context
            formatted_prompt = web_search.format(user_prompt=user_prompt)
            generated_content = self.model_manager.query_model(
                prompt=formatted_prompt,
                model_type="openai"
            )
            logger.info(f"Prompt: {formatted_prompt}")

            logger.info(f"Generated Content: {generated_content}")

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

            #step 1.1 Call scraper to get extra context.
            
            links = extract_links(generated_content)
            logger.info(f"Links: {links}")
            extra_context = await scrape_links(links)
            logger.info(f"Extra Context: {extra_context}")

            # Extract crawled image URLs from extra_context
            crawled_image_urls = extract_crawled_image_urls(extra_context)
            logger.info(f"Extracted Crawled Image URLs: {crawled_image_urls}")

            # 🚀 CLOUDINARY INTEGRATION FLOW
            logger.info("=" * 60)
            logger.info("🚀 STARTING CLOUDINARY INTEGRATION FLOW")
            logger.info("=" * 60)
            
            # Complete Cloudinary flow: Extract → Upload → Get CDN URLs → Create useimg tags
            cloudinary_useimg_tags = await upload_images_to_cloudinary(image_urls, crawled_image_urls, cloudinary_service)
            
            if cloudinary_useimg_tags:
                logger.info("✅ Cloudinary integration completed successfully!")
            else:
                logger.warning("⚠️  No Cloudinary URLs generated (no images uploaded)")
            
            logger.info("=" * 60)

            # Step 2: Generate follow-up questions
            
            # Build context with original structure but replace URLs
            scraped_context_generated_context = str(generated_content) + "\n" + str(extra_context)
            
            # 🔄 Replace old URLs with Cloudinary URLs if available
            if cloudinary_useimg_tags:
                logger.info("🔄 Replacing old image URLs with Cloudinary URLs...")
                scraped_context_generated_context = await replace_urls_with_cloudinary(
                    scraped_context_generated_context, 
                    image_urls, 
                    crawled_image_urls, 
                    cloudinary_useimg_tags
                )
            else:
                logger.info("ℹ️  No Cloudinary URLs available for replacement")

            # Store business context in BUSINESS phase (persistent)
            memory_service.add_conversation_turn(
                session_id=None,
                user_message=f"Business Context: {user_prompt}",
                ai_response=scraped_context_generated_context,
                project_id=final_project_id,
                phase=MemoryPhase.BUSINESS
            )
            formatted_question_prompt = question_prompt.format(business_info=scraped_context_generated_context)
            logger.info(f"formatted_question_prompt: {formatted_question_prompt}")
           
            generated_questions = self.model_manager.query_model_question(
                prompt=formatted_question_prompt,
                model_type="claude"
            )
            logger.info(f"Generated Questions (raw): {generated_questions}")
            cleaned_questions = clean_json_string(generated_questions)
            try:
                parsed_once_questions = json.loads(cleaned_questions)
            except Exception as e:
                logger.error(f"Error parsing generated questions JSON: {e}\nRaw: {generated_questions}\nCleaned: {cleaned_questions}")
                raise AppException(500, f"Failed to parse questions JSON: {str(e)}", "QUESTION_JSON_PARSE_ERROR")

            return {
                "success": True,
                "project_id": final_project_id,
                "questions": parsed_once_questions,
                "message": "Context and questions generated successfully",
                "type": "business_context"
            }
            
        except Exception as e:
            logger.error(f"Error generating business context: {e}", exc_info=True)
            raise AppException(500, f"Failed to generate context: {str(e)}", "CONTEXT_GENERATION_ERROR")

    def get_project_context(self, project_id: str, phase: str) -> str:
        """Get context for specific phase"""
        try:
            return memory_service.get_phase_memory(project_id, phase)
        except Exception as e:
            logger.error(f"Error getting project context: {e}")
            return ""
    
    def clear_web_content(self, project_id: str):
        """Clear web content to regenerate"""
        try:
            memory_service.replace_phase_memory(project_id, MemoryPhase.WEB, "", "")
            logger.info(f"Cleared web content for project {project_id}")
        except Exception as e:
            logger.error(f"Error clearing web content: {e}")
# Create singleton instance
context_service = ContextService()
