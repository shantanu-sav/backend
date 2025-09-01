import logging
import uuid
from app.utils.model_manager import ModelManager
from app.prompts.poc_prompts import discover_prompt, question_prompt
from app.core.exceptions import AppException
from app.data.dummy.poc_questions import QUESTIONS
from app.api.v1.services.memory_service import memory_service
import json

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
            
            # Store context in memory
            memory_service.add_conversation_turn(
                session_id=final_project_id,
                user_message=f"Business Context: {user_prompt}",
                ai_response=generated_content,
                project_id=final_project_id
            )
            
            # Step 2: Generate follow-up questions
            formatted_question_prompt = question_prompt.format(business_info=generated_content)
            generated_questions = self.model_manager.query_model_question(
                prompt=formatted_question_prompt,
                model_type="openai"
            )
            
            parsed_once_questions = json.loads(generated_questions)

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
    
# Create singleton instance
context_service = ContextService()
