"""
AI Domain Generation Prompt
Template for generating relevant domain names based on business context
"""

def get_ai_domains_prompt(project_summary: str) -> str:
    """
    Generate a prompt for creating relevant domain names based on project summary
    
    Args:
        project_summary (str): The project summary (3-4 lines describing the project)
        
    Returns:
        str: Formatted prompt for AI domain generation
    """
    return f"""Generate exactly 50 relevant and creative domain names based on the following project summary: {project_summary}. 

Requirements:
- Return only the list of domain names (one per line)
- All domain names must be in lowercase letters only
- No numbering, no additional text or explanation
- Make them relevant to the business context
- Include various TLD extensions (.com, .org, .net, .io, .co, .us, .xyz, .info, .me, .dev, .app, .tv, .gg)
- Be creative but professional
- Ensure domains are brandable and memorable
Domain names:"""