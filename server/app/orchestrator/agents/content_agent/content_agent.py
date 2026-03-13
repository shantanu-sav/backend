"""
Content Agent (The Copywriter)
===============================

Generates all user-facing text content for website projects.
Uses Claude Sonnet 4.5 for premium copywriting quality.

Version: 2.0.0
Timeout: 30 seconds (fast generation)
Failure Mode: Non-fatal (graceful fallback)
"""

import json
from typing import Any, Dict, List

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

# Import from organized modules
from .config import CONTENT_MODEL, CONTENT_TIMEOUT, MAX_RETRIES
from .prompts import CONTENT_SYSTEM_PROMPT, build_content_user_message
from .schema import ContentOutput
from .utils import validate_content_output, generate_content_fallback, transform_content_output

logger = TraceContextLogger(__name__)


# ══════════════════════════════════════════════════════════════════════
# Content Agent Implementation
# ══════════════════════════════════════════════════════════════════════


class ContentAgent(BaseAgent):
    """
    The Copywriter — writes every word the user's visitor will read.
    
    Generates all user-facing text content using Claude Sonnet 4.5.
    Produces structured JSON output conforming to ContentOutput schema.
    """
    
    @property
    def name(self) -> str:
        return "content_agent"
    
    @property
    def description(self) -> str:
        return "The Copywriter — generates all user-facing website text content"
    
    @property
    def version(self) -> str:
        return "2.0.0"
    
    @property
    def agent_type(self) -> AgentType:
        return AgentType.SHALLOW_REACT
    
    @property
    def timeout_seconds(self) -> int:
        return 90  # Content generation needs more time
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-haiku-4-5-20251001"}
    
    @property
    def fallback_llms(self) -> List[LLMConfig]:
        return [
            {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"},
        ]
    
    async def validate_input(self, context: AgentContext) -> None:
        """Validate that intent and blueprint are available."""
        agent_outputs = context.get("agent_outputs", {})
        
        if not agent_outputs.get("intent_agent"):
            raise ValueError("Content Agent requires intent_agent output (business brief)")
        
        if not agent_outputs.get("architecture"):
            logger.warning("Content Agent: architecture output missing. Content requirements may be limited.")
    
    async def execute(self, context: AgentContext) -> Dict[str, Any]:
        """
        Generate website content using Claude Sonnet.
        
        Returns:
            Dict with 'content' or 'data' key containing ContentOutput JSON,
            plus 'status' indicator.
        """
        logger.info(f"📝 [content_agent] ── STARTED ── session={context.session_id}")
        
        # Extract inputs
        agent_outputs = context.get("agent_outputs", {})
        intent = agent_outputs.get("intent_agent", {})
        blueprint = agent_outputs.get("architecture", {}).get("blueprint", {})
        
        # Build user message
        user_message = build_content_user_message(intent, blueprint)
        
        # Combine system and user prompts
        full_prompt = f"{CONTENT_SYSTEM_PROMPT}\n\n{user_message}"
        
        # Call LLM with retry logic
        max_retries = 1
        for attempt in range(max_retries + 1):
            try:
                logger.info(f"📝 [content_agent] Generating content (attempt {attempt + 1})")
                
                # Call LLM using base agent method
                content_text, model_used, _meta = await self.acall_llm(context, full_prompt)
                logger.info(f"📝 [content_agent] LLM responded — model_used={model_used}")
                
                # Handle potential markdown wrapping
                if "```json" in content_text:
                    content_text = content_text.split("```json")[1].split("```")[0].strip()
                elif "```" in content_text:
                    content_text = content_text.split("```")[1].split("```")[0].strip()
                
                content_output = json.loads(content_text)
                
                # Transform LLM output to match expected schema structure
                content_output = transform_content_output(content_output)
                logger.info(f"📝 [content_agent] Transformed output — pages={len(content_output.get('pages', []))}")
                
                # Validate with Pydantic schema
                try:
                    validated = ContentOutput.model_validate(content_output)
                    content_output = validated.model_dump()
                except Exception as validation_error:
                    logger.error(f"📝 [content_agent] Pydantic validation error: {validation_error}")
                    if attempt < max_retries:
                        user_message += f"\n\nPrevious output failed schema validation: {validation_error}. Ensure output matches ContentOutput schema."
                        full_prompt = f"{CONTENT_SYSTEM_PROMPT}\n\n{user_message}"  # Rebuild full prompt
                        continue
                    # Continue with unvalidated output if retries exhausted
                
                # Additional quality validation
                is_valid, errors = validate_content_output(content_output, intent)
                
                if is_valid:
                    logger.info(f"📝 [content_agent] ── COMPLETED ── pages={len(content_output.get('pages', []))}, products={len(content_output.get('products', []))}")
                    return {
                        "content": content_output,
                        "data": content_output,  # alias for extract_content_data()
                        "status": "ok",
                    }
                else:
                    logger.warning(f"📝 [content_agent] Validation failed: {errors}")
                    if attempt < max_retries:
                        user_message += f"\n\nPrevious attempt had issues: {', '.join(errors)}. Fix these and regenerate."
                        full_prompt = f"{CONTENT_SYSTEM_PROMPT}\n\n{user_message}"  # Rebuild full prompt
                        continue
                    else:
                        logger.warning("📝 [content_agent] Max retries reached, using output despite validation errors")
                        return {
                            "content": content_output,
                            "data": content_output,
                            "status": "ok",
                            "validation_warnings": errors
                        }
                
            except json.JSONDecodeError as e:
                logger.error(f"📝 [content_agent] JSON parse error: {e}")
                if attempt < max_retries:
                    user_message += "\n\nPrevious response was not valid JSON. Output ONLY a valid JSON object, no markdown, no explanation."
                    full_prompt = f"{CONTENT_SYSTEM_PROMPT}\n\n{user_message}"  # Rebuild full prompt
                    continue
                else:
                    logger.error("📝 [content_agent] JSON parse failed after retries, using fallback")
                    break
            
            except Exception as e:
                logger.error(f"📝 [content_agent] Generation error: {e}")
                if attempt >= max_retries:
                    break
        
        # If we get here, all attempts failed - use fallback
        logger.warning("📝 [content_agent] Using fallback content")
        fallback_content = generate_content_fallback(intent, blueprint)
        
        return {
            "content": fallback_content,
            "data": fallback_content,
            "status": "fallback",
            "error": "Content generation failed, using basic fallback"
        }
    
    async def on_cancel(self) -> None:
        logger.info("📝 [content_agent] Cancelled")
