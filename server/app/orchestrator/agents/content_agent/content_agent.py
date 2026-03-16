"""
Content Agent (The Copywriter)
===============================

Generates all user-facing text content for website projects.
Uses Claude Sonnet 4.5 for premium copywriting quality.

Version: 2.0.0
Timeout: 200 seconds (fast generation)
Failure Mode: Non-fatal (graceful fallback)
"""

import json
from typing import Any, Dict, List

from ..base_agent import BaseAgent, AgentContext, AgentType, LLMConfig
from ...utils.trace import TraceContextLogger

# Import from organized modules
from .config import MAX_RETRIES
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
        return AgentType.SINGLE_PASS
    
    @property
    def timeout_seconds(self) -> int:
        return 200  # Sonnet 4.5 needs ~180-200s for complex content (10K+ tokens)
    
    @property
    def preferred_llm(self) -> LLMConfig:
        return {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"}
    
    @property
    def fallback_llms(self) -> List[LLMConfig]:
        return [
            {"llm_type": "claude", "model_name": "claude-sonnet-4-5-20250929"},
            {"llm_type": "openai", "model_name": "gpt-4o-mini"},
        ]
    
    async def validate_input(self, context: AgentContext) -> None:
        """Validate that intent and blueprint are available."""
        agent_outputs = context.get("agent_outputs", {})
        
        intent_raw = agent_outputs.get("intent_agent")
        if not intent_raw:
            raise ValueError("Content Agent requires intent_agent output (business brief)")
        
        # Handle wrapped format: {"intent_output": {...}} or flat format
        intent = intent_raw.get("intent_output", intent_raw) if isinstance(intent_raw, dict) else intent_raw
        
        # Validate recommended fields (business_name can be null for generic sites)
        recommended_fields = ["business_description", "tone", "target_audience"]
        for field in recommended_fields:
            if not intent.get(field):
                logger.warning(f"Content Agent: missing recommended field '{field}'")
        
        # business_name is optional (can be null)
        if not intent.get("business_name"):
            logger.info("Content Agent: business_name is null (generic site)")
        
        architecture = agent_outputs.get("architecture")
        if not architecture:
            logger.warning("Content Agent: architecture output missing. Content requirements may be limited.")
            return
        
        # Validate content_requirements exists
        content_reqs = architecture.get("blueprint", {}).get("content_requirements")
        if not content_reqs:
            logger.warning("Content Agent: content_requirements missing from blueprint")
    
    # ── Architecture Extraction ──────────────────────────────────────

    @staticmethod
    def _resolve_nested_path(data: Dict[str, Any], path: str) -> Any:
        """
        Resolve a nested path in a dictionary using dot notation.

        Example:
            _resolve_nested_path(data, "design_system.typography")
            # Returns: data["design_system"]["typography"]
        """
        keys = path.split(".")
        current = data
        for key in keys:
            if isinstance(current, dict):
                current = current.get(key)
                if current is None:
                    return None
            else:
                return None
        return current

    def _extract_architecture(self, blueprint: Dict[str, Any]) -> Dict[str, Any]:
        """
        Dynamically extract architecture fields using blueprint._pruning_map["content"].

        Reads the pruning map embedded by the architecture agent and resolves
        each dot-separated field path. This makes the content agent adaptive —
        if the architecture agent updates the pruning map, content agent
        automatically picks up the new fields without code changes.

        Returns:
            Dict with dynamically extracted fields keyed by the last path segment.
        """
        pruning_map = blueprint.get("_pruning_map", {})
        content_fields = pruning_map.get("content", [])

        # Fallback to hardcoded fields if pruning map is missing (backwards compat)
        if not content_fields:
            logger.warning(
                "📝 [content_agent] No _pruning_map.content found in blueprint — "
                "using fallback field list"
            )
            content_fields = [
                "content_requirements",
                "design_system.typography",
            ]

        logger.info(f"📝 [content_agent] Pruning map fields for content: {content_fields}")

        extracted: Dict[str, Any] = {}
        for field_path in content_fields:
            value = self._resolve_nested_path(blueprint, field_path)

            # Key = last segment: "design_system.typography" → "typography"
            field_key = field_path.split(".")[-1]

            if value is None:
                extracted[field_key] = {} if field_key != "pages" else []
            elif isinstance(value, str):
                # Scalar strings kept as-is (e.g. style_direction)
                extracted[field_key] = value
            else:
                extracted[field_key] = value

        logger.info(
            f"📝 [content_agent] Extracted architecture fields: {list(extracted.keys())}"
        )
        return extracted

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
        
        # Handle wrapped intent format
        intent_raw = agent_outputs.get("intent_agent", {})
        intent = intent_raw.get("intent_output", intent_raw) if isinstance(intent_raw, dict) else intent_raw
        
        blueprint = agent_outputs.get("architecture", {}).get("blueprint", {})
        
        # Dynamic field extraction via pruning map
        architecture_data = self._extract_architecture(blueprint)
        
        # Build user message with pruned architecture data
        user_message = build_content_user_message(intent, blueprint, architecture_data)
        
        # Combine system and user prompts
        full_prompt = f"{CONTENT_SYSTEM_PROMPT}\n\n{user_message}"
        
        # Call LLM with retry logic
        max_retries = MAX_RETRIES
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
                        # Summarize errors instead of dumping full message to avoid timeout
                        error_str = str(validation_error)
                        if "validation error" in error_str.lower():
                            # Extract just the field names that failed
                            import re
                            failed_fields = re.findall(r'(\w+\.\w+(?:\.\w+)*)', error_str)
                            if failed_fields:
                                error_summary = f"Missing or invalid fields: {', '.join(set(failed_fields[:10]))}"  # Limit to 10
                            else:
                                error_summary = "Schema validation failed"
                        else:
                            error_summary = error_str[:200]  # Truncate long errors
                        
                        retry_msg = (
                            f"\n\nPrevious output failed schema validation: {error_summary}. "
                            "CRITICAL: products need 'slug' and 'features' fields, "
                            "sections need 'heading' string. Fix and regenerate."
                        )
                        user_message += retry_msg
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
