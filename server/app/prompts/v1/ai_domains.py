"""
AI Domain Generation Prompt
Template for generating relevant domain names based on business context
"""

def get_ai_domains_prompt(user_prompt: str) -> str:
    """
    Generate a prompt for creating relevant domain names based on user context
    
    Args:
        user_prompt (str): The original user prompt/business context
        
    Returns:
        str: Formatted prompt for AI domain generation
    """
    return f"""Generate exactly 50 relevant and creative domain names based on the following context: {user_prompt}. 

Requirements:
- Return only the list of domain names (one per line)
- No numbering, no additional text or explanation
- Make them relevant to the business context
- Include various TLD extensions (.com, .io, .ai, .co, etc.)
- Be creative but professional
- Ensure domains are brandable and memorable

Context: {user_prompt}

Domain names:"""