import logging
import uuid
import re
from app.utils.model_manager import ModelManager
from app.prompts.poc_prompts import discover_prompt, question_prompt, question_prompt_empty_context
from app.core.exceptions import AppException
from app.data.dummy.poc_questions import QUESTIONS
from app.api.v1.services.memory_service import memory_service
import json
from scraper.batch_crawler_simple import get_crawler_results

logger = logging.getLogger(__name__)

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
                memory_service.add_conversation_turn(
                    session_id=final_project_id,
                    user_message="Qa-answers",
                    ai_response=questions,
                    project_id=final_project_id
                )

                return {
                    "success": True,
                    "project_id": final_project_id,
                    "questions": {"follow_up_questions": []},
                    "message": "Context and questions generated successfully",
                    "type": "business_context"
                }

            
            # Step 1: Generate business context
            formatted_prompt = discover_prompt.format(user_prompt=user_prompt)
            generated_content = self.model_manager.query_model(
                prompt=formatted_prompt,
                model_type="openai"
            )
            logging.info(f"Prompt: {formatted_prompt}")

            # Store context in memory
            memory_service.add_conversation_turn(
                session_id=final_project_id,
                user_message=f"Business Context: {user_prompt}",
                ai_response=generated_content,
                project_id=final_project_id
            )

            # step 2, Get the links from generated_content
            links = self._extract_links(generated_content)
            try:
                #step 2.1 call scraper to get the more information from links
                if links:
                    more_info = await self._scrape_links(links)
                else:
                    more_info = ""
            except Exception as e:
                logging.error(f"Error extracting links or scraping: {e}")
                more_info = ""

            # Step 3 Generate follow-up questions
            if more_info:
                formatted_question_prompt = question_prompt.format(business_info=more_info)
            else:
                formatted_question_prompt = question_prompt_empty_context

            generated_questions = self.model_manager.query_model(
                prompt=formatted_question_prompt,
                model_type="openai"
            )
            
            # Parse JSON with error handling
            try:
                cleaned_json = self._clean_json_string(generated_questions)
                parsed_once_questions = json.loads(cleaned_json)
            except json.JSONDecodeError as e:
                logger.error(f"JSON parsing error at position {e.pos}: {e.msg}")
                logger.error(f"Generated questions content: {generated_questions[:500]}...")
                # Try to extract just the questions if JSON parsing fails
                try:
                    # Look for patterns like "follow_up_questions": [...] 
                    questions_match = re.search(r'"follow_up_questions"\s*:\s*\[(.*?)\]', generated_questions, re.DOTALL)
                    if questions_match:
                        questions_text = questions_match.group(1)
                        # Extract individual questions
                        question_matches = re.findall(r'"([^"]+)"', questions_text)
                        parsed_once_questions = {"follow_up_questions": question_matches}
                    else:
                        raise ValueError("Could not extract questions")
                except Exception as extraction_error:
                    logger.error(f"Question extraction failed: {extraction_error}")
                    # Fallback to a default structure
                    parsed_once_questions = {
                        "follow_up_questions": [
                            "Could you provide more details about your business requirements?",
                            "What specific challenges are you facing?",
                            "What are your main goals for this project?"
                        ]
                    }

            # Store questions in memory (convert back to string for memory service)
            memory_service.add_conversation_turn(
                session_id=final_project_id,
                user_message="Follow-up Questions",
                ai_response=generated_questions,
                project_id=final_project_id
            )

            return {
                "success": True,
                "project_id": final_project_id,
                "questions": parsed_once_questions,
                "message": "Context and questions generated successfully",
                "type": "business_context"
            }
            
        except Exception as e:
            logger.error(f"Error generating business context: {e}")
            raise AppException(500, f"Failed to generate context: {str(e)}", "CONTEXT_GENERATION_ERROR")

    def _clean_json_string(self, json_str: str) -> str:
        """Clean and fix common JSON formatting issues"""
        try:
            # Remove any markdown code block markers
            json_str = re.sub(r'```json\s*', '', json_str)
            json_str = re.sub(r'```\s*$', '', json_str)
            
            # Remove any extra whitespace
            json_str = json_str.strip()
            
            # Try to fix unterminated strings by finding unclosed quotes
            # This is a basic fix - for more complex cases, you might need a more sophisticated parser
            if json_str.count('"') % 2 != 0:
                # Odd number of quotes, likely an unterminated string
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
        logging.info(f"Extracted links: {links} {len(links)}")
        return links

    async def _scrape_links(self, links: list) -> dict:
        """Scrape additional information from the extracted links"""
        # Dummy implementation - replace with actual scraping logic
        results = await get_crawler_results(links, max_concurrent=3,timeout=30, max_pages=1)
        logging.info(f"Scraped results: {results}")
        return results

# Create singleton instance
context_service = ContextService()
