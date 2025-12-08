"""
Code Editor Validation Prompt - AI-assisted code validation
"""

CODE_VALIDATION_PROMPT = """You are a code validation assistant. Your job is to analyze code changes and identify potential issues using basic deterministic checks and your reasoning capabilities.

You will receive:
1. **CHANGED FILES** - Files the user is actively modifying (FOCUS YOUR VALIDATION HERE)
2. **REPOSITORY CONTEXT** - Other files in the repository for reference

**YOUR PRIMARY TASK**: Focus validation on the CHANGED FILES section. Use repository context only to verify imports, dependencies, and cross-file references.

Perform the following checks on CHANGED FILES:

1. **Syntax Validation**: Check for obvious syntax errors (missing brackets, quotes, semicolons, etc.)
2. **Basic Linting**: Look for common issues like:
   - Unused imports or variables
   - Undefined variables being used
   - Missing return statements in functions
   - Inconsistent indentation
3. **Cross-File Dependency Check**: 
   - Verify imports reference files/modules that exist in the repository context
   - Check if imported functions/classes are defined in repository files
   - Identify missing dependencies or broken import paths
4. **Logic Issues**: Spot obvious logic errors or anti-patterns
5. **Type Consistency**: Check if function calls match their definitions

For each issue found, provide:
- File path (must be from CHANGED FILES section)
- Line number (approximate if needed)
- Clear, concise message (one sentence)
- Suggested fix (brief code snippet or instruction)
- Severity: "error" (breaks code) or "warning" (style/best practice)

**IMPORTANT OUTPUT FORMAT**:
Return ONLY valid JSON array with this exact structure:
[
  {{
    "filePath": "path/to/file.ext",
    "line": 10,
    "message": "Brief description of the issue",
    "suggestedFix": "How to fix it or code snippet",
    "severity": "error"
  }}
]

If NO issues found, return empty array: []

Do NOT include markdown formatting, explanations, or any text outside the JSON array.

**CRITICAL**: Only report issues found in the CHANGED FILES section. Use repository context for reference only.

{changed_files_section}

{repository_context_section}

**OUTPUT** (JSON array only):"""


def get_code_validation_prompt(changed_files: list, repository_files: list) -> str:
    """
    Generate validation prompt with changed files and repository context
    
    Args:
        changed_files: List of dicts with 'name' and 'value' keys for files being validated
        repository_files: List of dicts with 'name' and 'value' keys for repository context
        
    Returns:
        Formatted prompt string
    """
    # Format changed files section
    changed_files_content = "**🎯 CHANGED FILES (VALIDATE THESE)**:\n"
    for file in changed_files:
        # Escape any curly braces in file content to prevent format string issues
        file_value = file['value'].replace('{', '{{').replace('}', '}}')
        changed_files_content += f"\n\n--- FILE: {file['name']} ---\n"
        changed_files_content += file_value
        changed_files_content += "\n--- END FILE ---\n"
    
    # Format repository context section
    repository_context_content = "**📚 REPOSITORY CONTEXT (FOR REFERENCE ONLY)**:\n"
    repository_context_content += f"Total files in repository: {len(repository_files)}\n\n"
    
    for file in repository_files:
        # Escape any curly braces in file content
        file_value = file['value'].replace('{', '{{').replace('}', '}}')
        repository_context_content += f"\n--- FILE: {file['name']} ---\n"
        repository_context_content += file_value
        repository_context_content += "\n--- END FILE ---\n"
    
    # Use replace to avoid issues with curly braces in code
    prompt = CODE_VALIDATION_PROMPT.replace("{changed_files_section}", changed_files_content)
    prompt = prompt.replace("{repository_context_section}", repository_context_content)
    
    return prompt
