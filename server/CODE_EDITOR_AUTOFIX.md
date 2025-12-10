# Code Editor Auto-Fix API

## Overview

The auto-fix pipeline automatically fixes validation issues using AI assistance with safety guarantees and audit trails.

## Endpoint

```
POST /api/v1/code-editor/{project_uid}/auto-fix
```

## Features

### 🔒 Security
- **Secret stripping**: Real secrets replaced with ENV_* placeholders before LLM call
- **Protected files**: Cannot modify node_modules, .git, .env, package-lock.json, etc.
- **Patch validation**: All patches validated for safety before application
- **No inline secrets**: Patches rejected if they contain real secret values

### 🔄 Retry Logic
- Up to 3 automatic fix attempts
- Re-validation after each attempt
- Stops on first successful fix
- All attempts logged for audit

### 📊 Audit Trail
- All prompts logged (with secrets stripped)
- All LLM responses stored
- All patches recorded in normalized format
- Validation results for each attempt
- Complete timeline of all attempts

## Request Format

```json
{
  "validationIssues": [
    {
      "filePath": "src/App.tsx",
      "line": 15,
      "message": "Unused variable 'count'",
      "suggestedFix": "Remove unused variable",
      "severity": "warning"
    }
  ],
  "validationBranch": "validation-1733835600"
}
```

**Note**: The `validationBranch` is returned from the `/validate` endpoint. This branch already contains the user's changes that were validated.

## Response Format

```json
{
  "success": true,
  "attempts": [
    {
      "attemptNumber": 1,
      "success": true,
      "patches": [
        {
          "filePath": "src/App.tsx",
          "patch": "@@ -3,1 +3,0 @@\n-  const count = 0;",
          "hunks": 1
        }
      ],
      "validationResult": {
        "totalIssues": 0,
        "errors": 0,
        "warnings": 0
      },
      "error": null,
      "timestamp": "2025-12-10T12:00:00Z"
    }
  ],
  "finalAttempt": 1,
  "fixApplied": true,
  "message": "Auto-fix succeeded on attempt 1. All validation issues resolved.",
  "secretsStripped": 0,
  "fixedFiles": [
    {
      "name": "src/App.tsx",
      "value": "import React from 'react';\n\nfunction App() {\n  return <div>Hello</div>;\n}"
    }
  ]
}
```

## Workflow

```
1. Fetch Files from Validation Branch
   ↓
2. Strip Secrets (replace with ENV_* placeholders)
   ↓
3. Validate Secret Stripping
   ↓
4. Generate Fix Prompt (with validation issues)
   ↓
5. Call LLM (Claude)
   ↓
6. Normalize LLM Response to Patches
   ↓
7. Validate Patch Safety
   ↓
8. Apply Patches
   ↓
9. Re-validate Fixed Code
   ↓
10. Success? → Done
    No? → Retry with new issues (up to 3 attempts)
```

## Safety Checks

### Secret Stripping Validation
- All secrets must be replaced with placeholders
- No real secret values in LLM prompt
- Abort if stripping fails

### Patch Safety Validation
- Protected files cannot be modified
- No inline secrets in patches
- No modification of infrastructure files
- Unified diff format required

### Abort Conditions
- Secret stripping fails
- Placeholder resolution fails
- LLM returns unparsable output
- Patch contains inline secrets
- Patch touches protected paths
- All 3 attempts fail

## Error Handling

### Secret Stripping Failed
```json
{
  "success": false,
  "message": "Secret stripping failed: Found inline secret. Manual intervention required.",
  "secretsStripped": 5
}
```

### Unsafe Patches
```json
{
  "success": false,
  "attempts": [
    {
      "attemptNumber": 1,
      "success": false,
      "error": "Unsafe patches detected: Attempting to modify protected file: .env"
    }
  ],
  "message": "Auto-fix failed after 3 attempts. Manual intervention required."
}
```

## Usage Example

### Step 1: Validate Code
```bash
curl -X POST https://api.example.com/api/v1/code-editor/{project_uid}/validate \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "files": [
      {"name": "src/App.tsx", "value": "...code..."}
    ]
  }'
```

**Response includes:**
```json
{
  "success": true,
  "issues": [...],
  "validationBranch": "validation-1733835600"
}
```

### Step 2: Auto-Fix Issues
```bash
curl -X POST https://api.example.com/api/v1/code-editor/{project_uid}/auto-fix \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "validationIssues": [...issues from step 1...],
    "validationBranch": "validation-1733835600"
  }'
```

### Step 3: Apply Fixed Files (if successful)
Use the `fixedFiles` from the response to update your code.

## Best Practices

1. **Always validate first**: Run validation before auto-fix
2. **Review patches**: Check the patches in the response before applying
3. **Monitor attempts**: If fixes consistently fail, review error messages
4. **Manual intervention**: Some issues require human judgment
5. **Audit trail**: Keep logs of all auto-fix attempts for compliance

## Limitations

1. **Simple patches only**: Complex refactoring may fail
2. **Context limitations**: Very large files may be truncated
3. **LLM dependency**: Requires Claude API availability
4. **No architectural changes**: Cannot modify project structure
5. **Protected files**: Some files intentionally excluded for safety

## AI Logging

All LLM calls are logged with:
- Provider: "claude"
- Model: "claude-3-sonnet"
- Prompt type: "code_autofix"
- Input/output tokens
- Execution time
- Project UID
- User ID

## Architecture

```
┌─────────────────────────────────────────────┐
│         code_editor_router.py               │
│  POST /{project_uid}/auto-fix               │
└─────────────────┬───────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────┐
│      code_editor_service.py                 │
│  auto_fix_issues()                          │
│  - Orchestrates fix pipeline                │
│  - Manages 3-attempt loop                   │
│  - Logs all activity                        │
└─────────────┬───────────────────────────────┘
              │
              ├──▶ SecretStripper (utils/secret_stripper.py)
              │    - Detects and strips secrets
              │    - Validates safe content
              │    - Summarizes errors
              │
              ├──▶ Auto-Fix Prompt (prompts/code_editor_autofix_prompt.py)
              │    - Generates LLM prompt
              │    - Formats files with line numbers
              │
              ├──▶ ModelManager (utils/model_manager.py)
              │    - Calls Claude LLM
              │
              ├──▶ PatchNormalizer (utils/patch_normalizer.py)
              │    - Normalizes LLM response
              │    - Validates patch safety
              │    - Applies patches
              │
              └──▶ AI Logger (services/ai_log_service.py)
                   - Logs all LLM calls
```

## Schemas

All schemas defined in `app/schemas/v1/code_editor.py`:
- `AutoFixRequest`
- `AutoFixResponse`
- `AutoFixAttempt`
- `FilePatch`
