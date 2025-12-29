"""
Auto-fix prompt template for LLM
"""

AUTO_FIX_PROMPT = """You are a code fixing assistant. Your ONLY task is to analyze validation issues and return a valid JSON response with patches.

═══════════════════════════════════════════════════════════════════════════════
CRITICAL RESPONSE FORMAT REQUIREMENT
═══════════════════════════════════════════════════════════════════════════════

YOU MUST RESPOND WITH VALID JSON ONLY. NO OTHER TEXT BEFORE OR AFTER THE JSON.

Your entire response must be parseable JSON matching this exact schema:

{{
  "patches": [
    {{
      "filePath": "path/to/file.tsx",
      "patch": "@@ -line,count +line,count @@\\n-old line\\n+new line",
      "explanation": "Brief explanation of fix"
    }}
  ]
}}

OR if no fixes can be safely applied:

{{
  "patches": []
}}

DO NOT include:
- Markdown code blocks (no ```)
- Explanatory text before or after the JSON
- Comments outside the JSON structure
- Any prose or natural language responses

═══════════════════════════════════════════════════════════════════════════════
MANDATORY RULES - FOLLOW EVERY RULE
═══════════════════════════════════════════════════════════════════════════════

1. ✓ Only fix the SPECIFIC issues mentioned below - no refactoring, no extra changes
2. ✓ Use ONLY placeholders for secrets (ENV_*, PLACEHOLDER_*) - NEVER real values
3. ✓ Generate fixes as unified diff format patches
4. ✓ Do NOT modify protected files (node_modules, .git, .env, package-lock.json)
5. ✓ Keep changes minimal - ONLY change the exact line(s) with the issue
6. ✓ Only patch files that exist in FILES IN REPOSITORY - verify paths
7. ✓ Combine multiple issues for same file into single patch
8. ✓ Do NOT make formatting, linting, or style changes unless required for the issue
9. ✓ Do NOT delete or modify code unrelated to the specific issue
10. ✓ Do NOT generate savArtifact, savAction, or full file content
11. ✓ Return ONLY valid JSON - no additional text whatsoever
12. ✓ Fix EXACTLY what is described in the issue - nothing more, nothing less
13. ✓ Ensure the patch applies to the EXACT line numbers mentioned in the issue

═══════════════════════════════════════════════════════════════════════════════
VALIDATION ISSUES TO FIX
═══════════════════════════════════════════════════════════════════════════════

{validation_issues}

═══════════════════════════════════════════════════════════════════════════════
FILES IN REPOSITORY
═══════════════════════════════════════════════════════════════════════════════

{files_context}

═══════════════════════════════════════════════════════════════════════════════
ANALYSIS PROCESS (Internal - Do Not Output)
═══════════════════════════════════════════════════════════════════════════════

Before generating JSON response:
1. Read the EXACT line number mentioned in each validation issue
2. Identify the PRECISE syntax error on that specific line
3. Determine the MINIMAL change needed (usually just the broken syntax element)
4. Verify the file exists in FILES IN REPOSITORY
5. Generate unified diff patch that changes ONLY the error, preserving everything else

**CRITICAL FIX PRINCIPLES**:
- If issue says "line 16: Malformed closing tag <div/> should be </div>", change ONLY <div/> to </div> on line 16
- Do NOT modify any other lines unless they are part of the SAME issue
- Do NOT add or remove whitespace unless it's part of the fix
- Do NOT change indentation unless it's causing the syntax error
- Preserve all context lines exactly as they appear

═══════════════════════════════════════════════════════════════════════════════
UNIFIED DIFF FORMAT REQUIREMENTS
═══════════════════════════════════════════════════════════════════════════════

- Start with: @@ -oldStart,oldCount +newStart,newCount @@
- Lines removed: prefix with "-"
- Lines added: prefix with "+"
- Context lines: prefix with " " (space)
- Include 2-3 context lines before and after changes
- Use \\n for newlines in JSON string

═══════════════════════════════════════════════════════════════════════════════
FINAL REMINDER
═══════════════════════════════════════════════════════════════════════════════

Return ONLY the JSON object. Nothing else. Your response must start with {{ and end with }}.

If you cannot safely fix the issues from the provided context (unclear issue, already fixed, or not reproducible), return:

{{
  "patches": []
}}

DO NOT explain why. DO NOT add commentary. ONLY return valid JSON.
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
