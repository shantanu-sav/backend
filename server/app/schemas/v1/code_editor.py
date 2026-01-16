"""
Code Editor API schemas for file operations
"""
from pydantic import BaseModel, Field
from typing import Optional, List


class FileItem(BaseModel):
    """Schema for individual file in repository"""
    name: str = Field(..., description="Full path in repository including filename (e.g., 'src/App.tsx')")
    type: str = Field(..., description="File type/extension (e.g., 'tsx', 'json', 'file')")
    size: int = Field(..., description="File size in bytes")
    lastModified: Optional[str] = Field(None, description="Last modified date in ISO format")
    value: Optional[str] = Field(None, description="File content (excluded for binary/large files)")
    binary: bool = Field(..., description="Whether file is binary")
    sizeExceeded: bool = Field(..., description="Whether file exceeds size limit")

    class Config:
        # Exclude None values from JSON response
        json_schema_extra = {
            "example": {
                "name": "src/App.tsx",
                "type": "tsx",
                "size": 2048,
                "lastModified": "2025-11-25T10:30:00Z",
                "value": "import React from 'react'...",
                "binary": False,
                "sizeExceeded": False
            }
        }


class FileError(BaseModel):
    """Schema for file fetch error details"""
    path: str = Field(..., description="File path that failed")
    error: str = Field(..., description="Error message")
    errorType: str = Field(..., description="Error type: not_found, permission_denied, network_error, rate_limit, decode_error")
    retriable: bool = Field(..., description="Whether this error can be retried")
    statusCode: Optional[int] = Field(None, description="HTTP status code if applicable")


class GitHubRateLimit(BaseModel):
    """Schema for GitHub API rate limit info"""
    limit: int = Field(..., description="Maximum requests per hour")
    remaining: int = Field(..., description="Remaining requests")
    reset: int = Field(..., description="Unix timestamp when limit resets")
    resetIn: Optional[str] = Field(None, description="Human-readable time until reset")


class ProjectFilesResponse(BaseModel):
    """Schema for project files response with metadata"""
    files: List[FileItem] = Field(..., description="List of successfully fetched files")
    totalFiles: int = Field(..., description="Total number of files in repository")
    fetchedFiles: int = Field(..., description="Number of successfully fetched files")
    failedFiles: List[FileError] = Field(default_factory=list, description="List of files that failed to fetch")
    allSucceeded: bool = Field(..., description="Whether all files were successfully fetched (false if any failed)")


class FileUpdate(BaseModel):
    """Schema for file update request"""
    name: str = Field(..., description="Full path in repository (e.g., 'src/App.tsx')")
    value: str = Field(..., description="New file content")

    class Config:
        json_schema_extra = {
            "example": {
                "name": "src/App.tsx",
                "value": "import React from 'react';\n\nfunction App() {\n  return <div>Hello</div>;\n}"
            }
        }


class FilesUpdateRequest(BaseModel):
    """Schema for bulk files update request"""
    files: List[FileUpdate] = Field(..., min_items=1, description="List of files to update")
    commitMessage: Optional[str] = Field("Update files via code editor", description="Git commit message")

    class Config:
        json_schema_extra = {
            "example": {
                "files": [
                    {"name": "src/App.tsx", "value": "import React from 'react';\n\nfunction App() {...}"},
                    {"name": "src/index.css", "value": "body { margin: 0; }"}
                ],
                "commitMessage": "Update App component and styles"
            }
        }


class FileUpdateResult(BaseModel):
    """Schema for individual file update result"""
    name: str = Field(..., description="File path")
    success: bool = Field(..., description="Whether update succeeded")
    error: Optional[str] = Field(None, description="Error message if failed")


class FilesUpdateResponse(BaseModel):
    """Schema for bulk files update response"""
    success: bool = Field(..., description="Overall success status")
    updatedFiles: int = Field(..., description="Number of successfully updated files")
    failedFiles: int = Field(..., description="Number of failed file updates")
    results: List[FileUpdateResult] = Field(..., description="Detailed results per file")
    commitSha: Optional[str] = Field(None, description="Git commit SHA if successful")
    message: str = Field(..., description="Summary message")


class ValidationIssue(BaseModel):
    """Schema for individual validation issue"""
    filePath: str = Field(..., description="File path where issue was found")
    line: int = Field(..., description="Line number of the issue")
    message: str = Field(..., description="Short AI-generated message explaining the issue")
    suggestedFix: Optional[str] = Field(None, description="Suggested code fix snippet")
    severity: str = Field(..., description="Issue severity: 'error' or 'warning'")

    class Config:
        json_schema_extra = {
            "example": {
                "filePath": "src/App.tsx",
                "line": 15,
                "message": "Unused variable 'count' - consider removing it",
                "suggestedFix": "Remove the unused variable or use it in your component",
                "severity": "warning"
            }
        }


class FileValidationRequest(BaseModel):
    """Schema for file validation request"""
    files: List[FileUpdate] = Field(..., min_items=1, description="List of files to validate")

    class Config:
        json_schema_extra = {
            "example": {
                "files": [
                    {"name": "src/App.tsx", "value": "import React from 'react';\n\nfunction App() {...}"}
                ]
            }
        }


class FileValidationResponse(BaseModel):
    """Schema for file validation response"""
    success: bool = Field(..., description="Whether validation completed successfully")
    issues: List[ValidationIssue] = Field(default_factory=list, description="List of validation issues found")
    totalIssues: int = Field(..., description="Total number of issues found")
    errors: int = Field(..., description="Number of error-level issues")
    warnings: int = Field(..., description="Number of warning-level issues")
    validationBranch: Optional[str] = Field(None, description="Temporary branch name used for validation")
    message: str = Field(..., description="Summary message")


class AutoFixRequest(BaseModel):
    """Schema for auto-fix request"""
    validationIssues: List[ValidationIssue] = Field(..., min_items=1, description="Validation issues to fix")
    validationBranch: str = Field(..., description="Branch name from validation response that contains the code with issues")

    class Config:
        json_schema_extra = {
            "example": {
                "validationIssues": [
                    {"filePath": "src/App.tsx", "line": 15, "message": "Unused variable 'count'", "suggestedFix": "Remove unused variable", "severity": "warning"}
                ],
                "validationBranch": "validation-1733835600"
            }
        }


class FilePatch(BaseModel):
    """Schema for file with complete fixed content"""
    filePath: str = Field(..., description="File path")
    content: str = Field(..., description="Complete fixed file content")
    linesChanged: int = Field(..., description="Number of lines that were modified")

    class Config:
        json_schema_extra = {
            "example": {
                "filePath": "src/App.tsx",
                "content": "import React from 'react';\n\nfunction App() {\n  return <div>Hello</div>;\n}",
                "linesChanged": 1
            }
        }


class AutoFixAttempt(BaseModel):
    """Schema for single auto-fix attempt"""
    attemptNumber: int = Field(..., description="Attempt number (1-3)")
    success: bool = Field(..., description="Whether attempt passed validation")
    patches: List[FilePatch] = Field(..., description="Normalized patches generated")
    validationResult: Optional[dict] = Field(None, description="Validation result after applying patch")
    error: Optional[str] = Field(None, description="Error message if attempt failed")
    timestamp: str = Field(..., description="ISO timestamp of attempt")


class AutoFixResponse(BaseModel):
    """Schema for auto-fix response"""
    success: bool = Field(..., description="Whether any attempt succeeded")
    attempts: List[AutoFixAttempt] = Field(..., description="List of all fix attempts")
    finalAttempt: int = Field(..., description="Number of attempts made (1-3)")
    fixApplied: bool = Field(..., description="Whether fix was successfully applied")
    message: str = Field(..., description="Summary message")
    secretsStripped: int = Field(default=0, description="Number of secrets stripped from context")
