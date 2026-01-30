"""
Test Error Extractor Prompt
Cleans raw pytest output and extracts structured error information for LLM to fix.
"""

def get_test_error_extraction_prompt(raw_stdout: str, raw_stderr: str) -> str:
    """
    Creates a prompt to extract clean, actionable error information from raw test output.
    
    Args:
        raw_stdout: Raw stdout from pytest execution
        raw_stderr: Raw stderr from test execution
        
    Returns:
        Prompt string for LLM to extract structured errors
    """
    
    prompt = f"""You are a Python backend debugging assistant. Your job is to analyze raw pytest output and extract ONLY the critical error information that needs to be fixed.

**Raw Test Output:**

STDOUT:
```
{raw_stdout}
```

STDERR:
```
{raw_stderr}
```

**Your Task:**

Extract and return a clean, structured summary of what broke and needs to be fixed. Focus ONLY on application code errors, not pytest infrastructure.

**Output Format (JSON):**

{{
  "error_type": "import_error" | "name_error" | "attribute_error" | "assertion_error" | "syntax_error" | "type_error" | "other",
  "error_summary": "Brief 1-sentence summary of what broke",
  "failing_file": "path/to/failing/file.py",
  "failing_line": 123,
  "error_message": "The actual error message",
  "root_cause": "Explanation of why this error occurred",
  "code_snippet": "The problematic code that caused the error (if available)",
  "traceback_key_lines": [
    "Key lines from traceback that show the error flow"
  ]
}}

**Rules:**
1. Ignore pytest warnings (DeprecationWarning, MovedIn20Warning, etc.)
2. Ignore SSH connection messages
3. Focus on the actual application code error
4. If multiple errors, focus on the ROOT error (usually the first collection error or import error)
5. Extract the exact file path and line number where the error occurred
6. Provide actionable fix suggestions

**Example:**

For error "NameError: name 'get_current_user' is not defined" in app/routes/auth.py:58, return:

{{
  "error_type": "name_error",
  "error_summary": "Function 'get_current_user' is not defined when used in Depends()",
  "failing_file": "app/routes/auth.py",
  "failing_line": 58,
  "error_message": "name 'get_current_user' is not defined",
  "root_cause": "The function get_current_user is being used in a Depends() decorator before it is defined or imported in the auth.py file",
  "code_snippet": "def get_current_user_profile(current_user: User = Depends(get_current_user)):",
  "traceback_key_lines": [
    "app/routes/auth.py:58: in <module>",
    "def get_current_user_profile(current_user: User = Depends(get_current_user)):",
    "E   NameError: name 'get_current_user' is not defined"
  ]
}}

Now analyze the provided test output and extract the error information:"""
    
    return prompt
