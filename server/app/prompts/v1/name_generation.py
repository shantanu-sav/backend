"""
Prompts for project name generation using AI models
"""

def get_project_name_generation_prompt(project_description: str) -> str:
    """
    Generate a prompt for AI models to create project names based on description
    
    Args:
        project_description (str): The user's project description/prompt
        
    Returns:
        str: Formatted prompt for AI model
    """
    return f"""
Based on the following project description, generate a concise, professional project name (2-5 characters maximum).
The name should be:
- Clear and descriptive
- Professional and business-appropriate
- Easy to remember
- No special characters or symbols

Project description: {project_description}

Return only the project name, nothing else.
"""
