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
        return f"""Analyze if this is a COMPLETE CHANGE or FEATURE UPDATE, then generate the summary accordingly.

EXISTING: {existing_summary}
NEW REQUEST: {user_prompt}

COMPLETE CHANGE (generate new summary ignoring existing):
- Different business/industry, rebranding, total redesign
- Examples: "change to restaurant site", "make it a gym website", "convert to portfolio"

FEATURE UPDATE (preserve core identity, add new features):
- Adding functionality, content, or minor changes
- Examples: "add contact form", "include testimonials", "add payment gateway"

Return 3-5 lines: Clear project purpose, target audience, key features, and industry. Use present tense, active voice.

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
