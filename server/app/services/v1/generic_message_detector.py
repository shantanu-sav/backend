"""
Generic Message Detector Service
Uses AI-powered prompt analysis to detect non-actionable messages (greetings, casual chat, gibberish).
"""

import logging

logger = logging.getLogger(__name__)


class GenericMessageDetector:
    """Detects generic messages that should be handled as chat rather than code generation"""
    
    DETECTION_PROMPT = """You are a message classifier. Your ONLY job is to determine if a user message is GENERIC (casual chat) or an ACTION REQUEST (code generation).

GENERIC MESSAGES - Return "true":
1. Greetings: "hi", "hello", "hey", "good morning", "namaste"
2. Non-action: "do nothing", "never mind", "forget it", "cancel"
3. Tests: "test", "demo", "check"
4. Questions about AI: "who are you", "what can you do"
5. Advice seeking: "any suggestions", "how to improve" (without specific action)
6. Acknowledgments: "thanks", "ok", "cool", "nice", "yes", "no"
7. Gibberish: "asdfgh", "qwerty", "random chars"
8. Off-topic: "weather", "sports", "movies", "food"
9. Unclear: very short or unclear messages

ACTION REQUESTS - Return "false":
1. Explicit creation: "create website", "build app", "make component"
2. Programming terms: "python", "javascript", "react", "API", "database"
3. Technical operations: "fix bug", "update code", "add feature"
4. Development requests: any specific coding or website building task
5. Third-party integrations: "stripe", "firebase", "supabase", "payment", "authentication", "auth"
6. Feature requests with tech: "with [technology]", "using [service]", "integration"
7. App types: "payment app", "todo app", "dashboard", "e-commerce"

CRITICAL RULES:
- You MUST respond with ONLY the word "true" or "false"
- NO explanations, NO other text, ONLY "true" or "false"
- "true" = generic message (casual chat)
- "false" = action request (code generation)
- If unsure, choose "false" to avoid blocking valid requests

EXAMPLES:
"hi" → true
"hello there" → true
"test" → true
"thanks" → true
"create a website" → false
"build a todo app" → false
"fix the button" → false
"add python code" → false
"payment app with stripe" → false
"stripe integration" → false
"i want an app with firebase" → false

USER MESSAGE: "{message}"

RESPOND WITH ONLY "true" OR "false":"""
    
    @classmethod
    def is_generic_message(cls, user_prompt: str, model_manager=None) -> bool:
        """
        Detect if user prompt is a generic message using AI classification.
        
        Args:
            user_prompt: The user's input message
            model_manager: ModelManager instance for AI classification
            
        Returns:
            bool: True if message is generic (should be chat), False if action request
        """
        if not user_prompt or not isinstance(user_prompt, str):
            return False
        
        # Strip whitespace
        user_prompt = user_prompt.strip()
        
        # Empty or very short messages (1-2 chars) - treat as generic
        if len(user_prompt) <= 2:
            logger.info(f"🔍 Generic detected: Too short - '{user_prompt}'")
            return True
        
        # If no model manager provided, assume action request
        if model_manager is None:
            logger.warning("⚠️ No model manager provided for generic detection - assuming action request")
            return False
        
        try:
            # Use the model manager for classification
            detection_prompt = cls.DETECTION_PROMPT.format(message=user_prompt)
            
            # Use the model manager's generate_content method (non-streaming for consistency)
            content, metadata = model_manager.generate_content(
                prompt=detection_prompt,
                model_type="openai"  # Use fast OpenAI model
            )
            
            # Extract and validate classification (should be exactly "true" or "false")
            response = content.strip().lower()
            
            # Strict validation - only accept "true" or "false"
            if response == "true":
                is_generic = True
            elif response == "false":
                is_generic = False
            else:
                # Invalid response - log warning and assume action request for safety
                logger.warning(f"⚠️ Invalid detection response: '{response}' - assuming action request")
                return False
            
            if is_generic:
                logger.info(f"🔍 Generic message detected - '{user_prompt}'")
            else:
                logger.info(f"✅ Action request detected - '{user_prompt[:50]}...'")
            
            return is_generic
            
        except Exception as e:
            logger.error(f"❌ Error in generic message detection: {e}", exc_info=True)
            # Fallback: assume it's an action request to avoid blocking code generation
            logger.warning("⚠️ Falling back to action request due to detection error")
            return False


# Singleton instance
generic_message_detector = GenericMessageDetector()
