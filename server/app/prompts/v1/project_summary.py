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
    existing_context = f"\n\nEXISTING PROJECT SUMMARY:\n{existing_summary}" if existing_summary else ""
    
    return f"""Generate a concise 3-5 line project summary based on the user's request.{existing_context}

USER REQUEST: {user_prompt}

Requirements:
- Clearly state the project's core purpose, target audience, and main features
- Include the industry/domain and key functionality
- If updating, incorporate new information while maintaining continuity
- Use clear, professional language in present tense and active voice
- Highlight what makes the project unique or valuable
- Make it descriptive enough for generating relevant domain names

Return ONLY the summary text (3-5 lines), no additional explanation.

Project summary:"""
