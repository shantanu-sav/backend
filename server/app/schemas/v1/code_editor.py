"""
Code Editor API schemas for file operations
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict


class FileItem(BaseModel):
    """
    Schema for individual file in repository
    
    Represents a single file from the project with metadata and optional content.
    Used for both listing files and fetching individual file contents.
    """
    name: str = Field(
        ..., 
        description="Full path in repository including filename (e.g., 'src/App.tsx', 'package.json')",
        examples=["src/App.tsx", "public/index.html", "package.json"]
    )
    type: str = Field(
        ..., 
        description="File type/extension without dot (e.g., 'tsx', 'json', 'css', 'file' for unknown)",
        examples=["tsx", "json", "css", "md", "file"]
    )
    size: int = Field(
        ..., 
        description="File size in bytes. Used to determine if content should be fetched",
        ge=0,
        examples=[2048, 156789, 1024]
    )
    lastModified: Optional[str] = Field(
        None, 
        description="Last modified date in ISO 8601 format (UTC). May be None if unavailable",
        examples=["2025-12-18T14:30:00Z", "2025-11-25T10:30:00Z"]
    )
    value: Optional[str] = Field(
        None, 
        description="File content as UTF-8 string. Excluded for binary files or files exceeding size limit. Base64 encoded for binary responses",
        examples=["import React from 'react';\n\nfunction App() {...}", "body { margin: 0; }"]
    )
    binary: bool = Field(
        ..., 
        description="Whether file is binary (images, PDFs, etc.). Binary files have no 'value' field",
        examples=[False, True]
    )
    sizeExceeded: bool = Field(
        ..., 
        description="Whether file size exceeds the requested size limit. Large files have no 'value' field",
        examples=[False, True]
    )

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
    """
    Schema for file fetch error details
    
    Contains detailed information about why a specific file could not be fetched.
    Used to provide actionable error messages to users.
    """
    path: str = Field(
        ..., 
        description="Relative file path in repository that failed to fetch",
        examples=["src/large-file.bin", "images/photo.jpg"]
    )
    error: str = Field(
        ..., 
        description="Human-readable error message explaining what went wrong",
        examples=["File not found in repository", "Rate limit exceeded", "File too large to fetch"]
    )
    errorType: str = Field(
        ..., 
        description="Machine-readable error category for programmatic handling: 'not_found', 'permission_denied', 'network_error', 'rate_limit', 'decode_error', 'size_exceeded'",
        examples=["not_found", "rate_limit", "decode_error"]
    )
    retriable: bool = Field(
        ..., 
        description="Whether this error can be retried. True for transient errors (network, rate limit), False for permanent errors (not found, permission)",
        examples=[True, False]
    )
    statusCode: Optional[int] = Field(
        None, 
        description="HTTP status code from GitHub API if applicable (404, 403, 500, etc.)",
        examples=[404, 403, 500],
        ge=100,
        le=599
    )


class GitHubRateLimit(BaseModel):
    """
    Schema for GitHub API rate limit information
    
    Provides details about current API usage and remaining quota.
    Used to inform users when rate limits are approaching.
    """
    limit: int = Field(
        ..., 
        description="Maximum number of API requests allowed per hour for current token",
        examples=[5000, 60],
        ge=0
    )
    remaining: int = Field(
        ..., 
        description="Number of API requests remaining in current rate limit window",
        examples=[4850, 42],
        ge=0
    )
    reset: int = Field(
        ..., 
        description="Unix timestamp (seconds since epoch) when the rate limit window resets",
        examples=[1734534600, 1734538200],
        ge=0
    )
    resetIn: Optional[str] = Field(
        None, 
        description="Human-readable time remaining until rate limit resets (e.g., '15 minutes', '1 hour')",
        examples=["15 minutes", "1 hour", "30 seconds"]
    )


class ProjectFilesResponse(BaseModel):
    """
    Schema for project files response with metadata
    
    Returns complete file tree from GitHub repository with success/failure statistics.
    Includes both successfully fetched files and error details for failed files.
    """
    files: List[FileItem] = Field(
        ..., 
        description="Array of successfully fetched files with content and metadata",
        examples=[[{"name": "src/App.tsx", "type": "tsx", "size": 2048, "binary": False, "sizeExceeded": False}]]
    )
    totalFiles: int = Field(
        ..., 
        description="Total number of files found in repository (including successful and failed)",
        examples=[50, 120],
        ge=0
    )
    fetchedFiles: int = Field(
        ..., 
        description="Number of files successfully fetched with content",
        examples=[48, 115],
        ge=0
    )
    failedFiles: List[FileError] = Field(
        default_factory=list, 
        description="Array of files that failed to fetch with error details. Empty if all succeeded"
    )
    allSucceeded: bool = Field(
        ..., 
        description="True if all files were successfully fetched, False if any failed. Quick status check",
        examples=[True, False]
    )


class FileUpdate(BaseModel):
    """
    Schema for single file update request
    
    Represents a single file to be updated in the repository.
    Used as part of bulk file update operations.
    """
    name: str = Field(
        ..., 
        description="Full relative path in repository including filename. Must match existing file or be a new file path",
        examples=["src/App.tsx", "src/components/Button.tsx", "README.md"],
        min_length=1
    )
    value: str = Field(
        ..., 
        description="Complete new file content as UTF-8 string. Will replace existing content entirely",
        examples=[
            "import React from 'react';\n\nfunction App() {\n  return <div>Hello</div>;\n}",
            "# My Project\n\nProject description here"
        ]
    )

    class Config:
        json_schema_extra = {
            "example": {
                "name": "src/App.tsx",
                "value": "import React from 'react';\n\nfunction App() {\n  return <div>Hello</div>;\n}"
            }
        }


class FilesUpdateRequest(BaseModel):
    """
    Schema for bulk files update request
    
    Request body for updating multiple files in a single atomic commit.
    All files are updated together or none are updated if any error occurs.
    """
    files: List[FileUpdate] = Field(
        ..., 
        min_items=1,
        max_items=50,
        description="Array of files to update. Minimum 1 file, maximum 50 files per request for performance",
        examples=[[
            {"name": "src/App.tsx", "value": "import React from 'react';..."},
            {"name": "src/index.css", "value": "body { margin: 0; }"}
        ]]
    )
    commitMessage: Optional[str] = Field(
        "Update files via code editor", 
        description="Git commit message describing the changes. If not provided, uses default message",
        examples=["Update App component and styles", "Fix navigation bug", "Add new feature"],
        max_length=500
    )
    branch: Optional[str] = Field(
        "development",
        description="Target branch for the commit. Defaults to 'development'",
        examples=["development", "main", "feature/new-ui"],
        max_length=255
    )

    class Config:
        json_schema_extra = {
            "example": {
                "files": [
                    {"name": "src/App.tsx", "value": "import React from 'react';\n\nfunction App() {...}"},
                    {"name": "src/index.css", "value": "body { margin: 0; }"}
                ],
                "commitMessage": "Update App component and styles",
                "branch": "development"
            }
        }


class FileUpdateResult(BaseModel):
    """
    Schema for individual file update result
    
    Contains success/failure status for a single file within a bulk update.
    Used to provide detailed feedback on which files succeeded or failed.
    """
    name: str = Field(
        ..., 
        description="File path that was attempted to update",
        examples=["src/App.tsx", "package.json"]
    )
    success: bool = Field(
        ..., 
        description="Whether this specific file update succeeded",
        examples=[True, False]
    )
    error: Optional[str] = Field(
        None, 
        description="Error message if update failed. None if successful",
        examples=["File not found", "Invalid file content", "Permission denied", None]
    )


class FilesUpdateResponse(BaseModel):
    """Schema for bulk files update response"""
    success: bool = Field(..., description="Overall success status")
    updatedFiles: int = Field(..., description="Number of successfully updated files")
    failedFiles: int = Field(..., description="Number of failed file updates")
    results: List[FileUpdateResult] = Field(..., description="Detailed results per file")
    commitSha: Optional[str] = Field(None, description="Git commit SHA if successful")
    message: str = Field(..., description="Summary message")
    deploymentInfo: Optional[Dict] = Field(None, description="Auto-deployment information for backend/frontend")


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
