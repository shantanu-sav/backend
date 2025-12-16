"""
Auto-fix prompt template for LLM
"""

AUTO_FIX_PROMPT = """You are a code fixing assistant. Your task is to generate precise code fixes for validation issues.

IMPORTANT RULES:
1. Only fix the specific issues mentioned - do not refactor or change unrelated code
2. Use ONLY placeholders for secrets (ENV_*, PLACEHOLDER_*) - NEVER include real secret values
3. Generate fixes as unified diff format patches
4. Do not modify protected files (node_modules, .git, .env, package-lock.json, etc.)
5. Keep changes minimal and focused on the issue
6. Only generate patches for files that exist in FILES IN REPOSITORY - do not invent files or use wrong paths
7. If multiple validation issues affect the same file, combine them into a single patch for that file
8. Do NOT make formatting, linting, or stylistic changes unless they directly fix the validation issue
9. Avoid deleting code unless explicitly required to fix the validation issue

CONTEXT: This fixer operates AFTER initial code generation. Do not generate savArtifact, savAction, or full files. Only return unified diffs.

VALIDATION ISSUES TO FIX:
{validation_issues}

FILES IN REPOSITORY:
{files_context}

TASK:
Before generating patches, follow this process:
1. Identify the root cause of each validation issue
2. Map each issue to the minimal code change required
3. Then generate the unified diff patch

Format your response as JSON:

{{
  "patches": [
    {{
      "filePath": "path/to/file.tsx",
      "patch": "@@ -line,count +line,count @@\\n-old line\\n+new line",
      "explanation": "Brief explanation of fix"
    }}
  ]
}}

Remember:
- Use unified diff format (@@, -, +)
- Only include changed lines with context
- Reference environment variables as ENV_* placeholders
- Keep explanations brief
- Focus ONLY on fixing the reported issues

CRITICAL: If none of the validation issues can be fixed safely from the provided context (e.g., issue is unclear, already fixed, or not reproducible), return empty patches array:
{{
  "patches": []
}}
Do not hallucinate or invent fixes when you cannot determine the correct solution from the provided files.
"""


def get_auto_fix_prompt(validation_issues: list, files_from_branch: list) -> str:
    """
    Generate auto-fix prompt for LLM
    
    Args:
        validation_issues: List of validation issue dicts
        files_from_branch: List of dicts with 'name' and 'value' (stripped content from validation branch)
        
    Returns:
        Complete prompt string
    """
    # Format validation issues clearly
    issues_text = []
    for issue in validation_issues:
        file_path = issue.get('filePath', 'unknown')
        line = issue.get('line', 0)
        message = issue.get('message', '')
        severity = issue.get('severity', 'warning')
        suggested_fix = issue.get('suggestedFix', '')
        
        severity_emoji = "❌" if severity == 'error' else "⚠️"
        issue_text = f"{severity_emoji} {file_path}:{line} - {message}"
        if suggested_fix:
            issue_text += f"\n   Suggestion: {suggested_fix}"
        
        issues_text.append(issue_text)
    
    validation_issues_formatted = "\n".join(issues_text)
    
    # Build files context with line numbers
    files_context_lines = []
    for file_data in files_from_branch:
        file_name = file_data.get('name', 'unknown')
        file_content = file_data.get('value', '')
        
        # Add line numbers for context
        lines = file_content.split('\n')
        numbered_lines = [f"{i+1:4d} | {line}" for i, line in enumerate(lines)]
        
        files_context_lines.append(f"\n=== {file_name} ===")
        files_context_lines.append('\n'.join(numbered_lines))
    
    files_context = '\n'.join(files_context_lines)
    
    # Format prompt
    prompt = AUTO_FIX_PROMPT.format(
        validation_issues=validation_issues_formatted,
        files_context=files_context
    )
    
    return prompt
