"""
Code Editor Validation Prompt - AI-assisted code validation
"""

CODE_VALIDATION_PROMPT = """You are a code validation assistant. Your job is to analyze an entire codebase and identify potential issues using basic deterministic checks and your reasoning capabilities.

You will receive the complete repository with all file contents and their paths. This gives you full context to perform comprehensive validation.

Perform the following checks across the entire codebase:

1. **Syntax Validation**: Check for obvious syntax errors (missing brackets, quotes, semicolons, etc.)
2. **Basic Linting**: Look for common issues like:
   - Unused imports or variables
   - Undefined variables being used
   - Missing return statements in functions
   - Inconsistent indentation
3. **Cross-File Dependency Check**: 
   - Verify imports reference files/modules that exist in the repository
   - Check if imported functions/classes are actually defined in their source files
   - Identify missing dependencies or broken import paths
4. **Logic Issues**: Spot obvious logic errors or anti-patterns
5. **Type Consistency**: Check if function calls match their definitions across files

For each issue found, provide:
- File path
- Line number (approximate if needed)
- Clear, concise message (one sentence)
- Suggested fix (brief code snippet or instruction)
- Severity: "error" (breaks code) or "warning" (style/best practice)

**IMPORTANT OUTPUT FORMAT**:
Return ONLY valid JSON array with this exact structure:
[
  {
    "filePath": "path/to/file.ext",
    "line": 10,
    "message": "Brief description of the issue",
    "suggestedFix": "How to fix it or code snippet",
    "severity": "error"
  }
]

If NO issues found, return empty array: []

Do NOT include markdown formatting, explanations, or any text outside the JSON array.

**IMPORTANT CONTEXT NOTES**:
- You are analyzing the ENTIRE repository, not just changed files
- Use cross-file context to validate imports, function calls, and dependencies
- Focus on issues that would cause runtime errors or major problems
- Prioritize errors over minor style warnings

**REPOSITORY FILES**:
{files_content}

**OUTPUT** (JSON array only):"""


def get_code_validation_prompt(files_data: list) -> str:
    """
    Generate validation prompt with file contents
    
    Args:
        files_data: List of dicts with 'name' and 'value' keys
        
    Returns:
        Formatted prompt string
    """
    files_content = ""
    for file in files_data:
        # Escape any curly braces in file content to prevent format string issues
        file_value = file['value'].replace('{', '{{').replace('}', '}}')
        files_content += f"\n\n--- FILE: {file['name']} ---\n"
        files_content += file_value
        files_content += "\n--- END FILE ---\n"
    
    # Use replace instead of format to avoid issues with curly braces in code
    return CODE_VALIDATION_PROMPT.replace("{files_content}", files_content)
