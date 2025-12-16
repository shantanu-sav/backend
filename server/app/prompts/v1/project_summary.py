"""
Project Summary Generation Prompt
Template for generating or updating a concise project summary based on user prompts
"""

def get_project_summary_prompt(user_prompt: str, existing_summary: str = None) -> str:
    """
    Generate a prompt for creating or updating a project summary
    
    Args:
        user_prompt (str): The current user prompt/request
        existing_summary (str, optional): The existing project summary to update
        
    Returns:
        str: Formatted prompt for project summary generation
    """
    if existing_summary:
        return f"""Analyze the request type and decide: KEEP existing, UPDATE existing, or REPLACE completely.

EXISTING: {existing_summary}
NEW REQUEST: {user_prompt}

DECISION RULES:

1. IGNORE & KEEP UNCHANGED (DO NOT modify summary for these):
   - UI/Design changes: "remove logo", "change header", "update footer", "change colors", "add button"
   - Minor styling: "make it responsive", "fix layout", "adjust spacing"
   → Return the EXISTING summary exactly as-is, word for word

2. UPDATE EXISTING (add significant feature to existing business):
   - Major service integration: "add payment gateway", "integrate AI chatbot", "add e-commerce"
   - Core functionality
   - Business name changes: "rename to [NewName]"
   → Keep core purpose, update with new major feature/name

3. REPLACE COMPLETELY (different product/business):
   - Completely different application: Calculator → Snake game, Portfolio → E-commerce
   - Different industry: Restaurant → Gym, Blog → Social network
   - Different core purpose: Any request that makes the existing business irrelevant
   → Generate BRAND NEW summary, ignore existing completely

CRITICAL DETECTION EXAMPLES:
- Calculator website + "make snake game" → REPLACE (completely different app)
- AI builder + "remove logo" → KEEP UNCHANGED (just UI change)
- Ecommerce + "add payment gateway" → UPDATE (major feature for same business)

Return 3-5 lines: Clear project purpose, target audience, key features, industry. Use present tense, active voice.

Project summary:"""
    else:
        return f"""Generate a concise 3-5 line project summary based on the user's request.

USER REQUEST: {user_prompt}

Requirements:
- Clearly state the project's core purpose, target audience, and main features
- Include the industry/domain and key functionality
- Use clear, professional language in present tense and active voice
- Highlight what makes the project unique or valuable
- Make it descriptive enough for generating relevant domain names

Return ONLY the summary text (3-5 lines), no additional explanation.

Project summary:"""
