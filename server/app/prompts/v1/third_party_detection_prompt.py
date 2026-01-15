"""
Third-Party Integration Detection Prompts

Dynamic prompt templates for detecting third-party services from user requests.
"""


class ThirdPartyDetectionPrompt:
    """Prompt templates for third-party service detection"""
    
    DETECTION_SYSTEM_PROMPT = """Detect third-party integrations requiring credentials.

User Prompt: "{user_prompt}"

Return JSON array of services with: service_name, npm_package, env_variables[], credential_message (URL <200 chars), setup_code_summary.

Examples:
"Stripe payment" → [{{"service_name":"Stripe","npm_package":"stripe","env_variables":["STRIPE_SECRET_KEY"],"credential_message":"https://dashboard.stripe.com/apikeys","setup_code_summary":"Init Stripe"}}]
"Simple website" → []

Return ONLY JSON array."""
    
    @staticmethod
    def build_detection_prompt(user_prompt: str) -> str:
        """
        Build detection prompt with user's request.
        
        Args:
            user_prompt: The user's original request
            
        Returns:
            Formatted prompt for AI detection
        """
        return ThirdPartyDetectionPrompt.DETECTION_SYSTEM_PROMPT.format(user_prompt=user_prompt)
