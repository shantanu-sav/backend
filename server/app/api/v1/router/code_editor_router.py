"""
Code Editor API routes for file operations
"""
import logging
import traceback
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.models.database import get_db
from app.core.security import verify_token
from app.schemas.v1.code_editor import (
    ProjectFilesResponse, 
    FileItem, 
    FilesUpdateRequest, 
    FilesUpdateResponse,
    FileValidationRequest,
    FileValidationResponse,
    AutoFixRequest,
    AutoFixResponse
)
from app.services.v1.code_editor_service import CodeEditorService
from app.services.v1.validation_service import ValidationService
from app.services.v1.project_service import ProjectService
from app.services.v1.user_service import UserService
from app.models.deployment import Deployment
from app.core.constants import GITHUB_REPO_PREFIX, GITHUB_USERNAME
from app.core.config import settings
from deployment.vcl.robust_vercel_deployer import VercelDeployer
from deployment.fly.fly_backend_deployer import FlyBackendDeployer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/code-editor", tags=["Code Editor"])


@router.get("/{project_uid}/files", response_model=ProjectFilesResponse)
async def get_project_files(
    project_uid: str,
    branch: str = Query("development", description="Git branch to fetch files from"),
    size_limit_mb: float = Query(1.0, ge=0.1, le=10.0, description="Maximum file size in MB (0.1 to 10)"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get all project files from GitHub repository with complete metadata.
    
    Returns files with:
    - name: Full file path (e.g., "src/App.tsx")
    - type: File extension (e.g., "tsx", "json")
    - size: File size in bytes
    - lastModified: Last modified date (ISO format)
    - value: File content (excluded for binary/large files)
    - binary: Whether file is binary
    - sizeExceeded: Whether file exceeds size limit
    
    Args:
        project_uid: Unique identifier of the project
        branch: Git branch name (default: "development")
        size_limit_mb: Maximum file size to fetch content in MB (default: 1.0)
    
    Returns:
        ProjectFilesResponse: Object with files array and metadata
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_info)
        
        # Verify user has access to project
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user.id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Convert size limit to bytes
        size_limit_bytes = int(size_limit_mb * 1024 * 1024)
        
        # Get files from GitHub
        code_editor_service = CodeEditorService()
        result = code_editor_service.get_project_files(
            project_uid=project_uid,
            branch=branch,
            size_limit_bytes=size_limit_bytes
        )
        
        # Check for errors
        if not result.get("success", True):
            raise HTTPException(
                status_code=400, 
                detail=result.get("error", "Failed to fetch project files")
            )
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching project files: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@router.get("/{project_uid}/files/content", response_model=FileItem)
async def get_single_file_content(
    project_uid: str,
    path: str = Query(..., description="File path in repository (e.g., 'src/App.tsx')"),
    branch: str = Query("development", description="Git branch to fetch file from"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get a single file content from GitHub repository.
    Useful for retrying failed files or fetching individual files on-demand.
    
    Args:
        project_uid: Unique identifier of the project
        path: File path in repository
        branch: Git branch name (default: "development")
    
    Returns:
        FileItem: Single file with metadata and content
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_info)
        
        # Verify user has access to project
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user.id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Get file content
        code_editor_service = CodeEditorService()
        result = code_editor_service.get_single_file_content(
            project_uid=project_uid,
            file_path=path,
            branch=branch
        )
        
        # Check for errors
        if not result.get("success", False):
            error_type = result.get("errorType", "unknown")
            status_code = result.get("statusCode", 500)
            
            if error_type == "not_found":
                raise HTTPException(status_code=404, detail=result.get("error", "File not found"))
            elif error_type == "permission_denied":
                raise HTTPException(status_code=403, detail=result.get("error", "Access denied"))
            else:
                raise HTTPException(status_code=status_code, detail=result.get("error", "Failed to fetch file"))
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching single file: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@router.put("/{project_uid}/files")
async def update_project_files(
    project_uid: str,
    update_request: "FilesUpdateRequest",
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Update multiple files in GitHub repository with a single commit.
    
    Creates a new commit with all file changes. Files are updated atomically - 
    either all succeed or none are committed.
    
    Args:
        project_uid: Unique identifier of the project
        update_request: Request body with files to update
    
    Returns:
        FilesUpdateResponse: Update results with commit SHA
    """
    from app.schemas.v1.code_editor import FilesUpdateRequest, FilesUpdateResponse
    
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_info)
        
        # Verify user has access to project
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user.id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Validate files
        if not update_request.files or len(update_request.files) == 0:
            raise HTTPException(status_code=400, detail="No files provided for update")
        
        # Convert Pydantic models to dicts
        files_data = [{"name": f.name, "value": f.value} for f in update_request.files]
        
        # Update files in GitHub (always uses development branch)
        code_editor_service = CodeEditorService()
        result = code_editor_service.update_project_files(
            project_uid=project_uid,
            files=files_data,
            commit_message=update_request.commitMessage
        )
        
        # Check for errors
        if not result.get("success", False):
            raise HTTPException(
                status_code=400,
                detail=result.get("message", "Failed to update files")
            )
        
        # Auto-deploy based on changed files
        deployment_info = {}
        try:
            changed_files = [f["name"] for f in files_data]
            logger.info(f"📝 Files changed: {changed_files}")
            
            # Determine deployment targets
            has_backend_changes = any(f.startswith("backend/") for f in changed_files)
            has_frontend_changes = any(not f.startswith("backend/") for f in changed_files)
            
            logger.info(f"🎯 Deployment targets - Backend: {has_backend_changes}, Frontend: {has_frontend_changes}")
            
            # Get deployment record for GitHub URL
            deployment = db.query(Deployment).filter(
                Deployment.project_id == project.id,
                Deployment.deployment_type == "DEVELOPMENT"
            ).first()
            
            github_repo_url = deployment.github_repo_url if deployment else None
            
            # Deploy backend if backend files changed
            if has_backend_changes and github_repo_url:
                try:
                    logger.info(f"🚀 Deploying backend for {project_uid} from GitHub")
                    backend_app_name = f"{GITHUB_REPO_PREFIX}backend-{project_uid}-development"
                    
                    fly_deployer = FlyBackendDeployer(
                        fly_api_token=settings.fly_api_token,
                        github_token=settings.repo_token
                    )
                    
                    # Deploy from GitHub repository
                    backend_result = fly_deployer.deploy_from_github(
                        github_url=github_repo_url,
                        app_name=backend_app_name,
                        branch="development",
                        backend_folder="backend",
                        environment="development"
                    )
                    
                    deployment_info["backend"] = {
                        "success": backend_result.get("success", False),
                        "app_url": backend_result.get("app_url"),
                        "message": backend_result.get("message", "Backend deployment triggered")
                    }
                    
                    if backend_result.get("success"):
                        logger.info(f"✅ Backend deployed: {backend_result.get('app_url')}")
                    else:
                        logger.error(f"❌ Backend deployment failed: {backend_result.get('error')}")
                        
                except Exception as backend_error:
                    logger.error(f"❌ Backend deployment failed: {str(backend_error)}")
                    deployment_info["backend"] = {
                        "success": False,
                        "error": str(backend_error)
                    }
            elif has_backend_changes and not github_repo_url:
                logger.warning(f"⚠️ Backend changes detected but no GitHub URL found")
                deployment_info["backend"] = {
                    "success": False,
                    "error": "GitHub repository URL not found in deployment record"
                }
            
            # Deploy frontend if non-backend files changed
            if has_frontend_changes:
                try:
                    logger.info(f"🚀 Deploying frontend for {project_uid}")
                    project_name = f"{GITHUB_REPO_PREFIX}{project_uid}"
                    
                    vercel_deployer = VercelDeployer(
                        token=settings.vercel_token,
                        team_id=settings.vercel_team_id
                    )
                    
                    # Create deployment from development branch
                    deployment = vercel_deployer.create_deployment(
                        project_name=project_name,
                        branch="development",
                        target=None  # Preview deployment
                    )
                    
                    deployment_id = deployment.get("id")
                    deployment_url = deployment.get("url")
                    
                    if deployment_id:
                        # Wait for deployment to complete
                        final_status = vercel_deployer.wait_for_deployment(deployment_id)
                        
                        deployment_info["frontend"] = {
                            "success": final_status.get("status") == "READY",
                            "deployment_url": final_status.get("url"),
                            "deployment_id": deployment_id,
                            "status": final_status.get("status")
                        }
                        logger.info(f"✅ Frontend deployed: {final_status.get('url')}")
                    else:
                        deployment_info["frontend"] = {
                            "success": False,
                            "error": "No deployment ID returned"
                        }
                except Exception as frontend_error:
                    logger.error(f"❌ Frontend deployment failed: {str(frontend_error)}")
                    deployment_info["frontend"] = {
                        "success": False,
                        "error": str(frontend_error)
                    }
        except Exception as deploy_error:
            logger.error(f"❌ Deployment error: {str(deploy_error)}")
            deployment_info["error"] = str(deploy_error)
        
        # Add deployment info to response
        if deployment_info:
            result["deploymentInfo"] = deployment_info
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating project files: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@router.post("/{project_uid}/validate", response_model=FileValidationResponse)
async def validate_project_files(
    project_uid: str,
    validation_request: FileValidationRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Validate code files using AI-assisted validation.
    
    Creates a temporary validation branch from development, commits the changes,
    and uses LLM to analyze the code for:
    - Syntax errors
    - Basic linting issues (unused variables, imports, etc.)
    - Simple dependency checks
    - Logic issues and anti-patterns
    
    Returns structured validation results with:
    - File path
    - Line number
    - Issue message
    - Suggested fix
    - Severity (error/warning)
    
    The validation branch is automatically cleaned up after validation if no issues found,
    otherwise kept for auto-fix usage.
    
    Args:
        project_uid: Unique identifier of the project
        validation_request: Request body with files to validate
    
    Returns:
        FileValidationResponse: Validation results with issues found
        
    Example Response:
        {
            "success": true,
            "issues": [
                {
                    "filePath": "client/src/App.css",
                    "line": 10,
                    "message": "Missing CSS selector before opening brace - selector cannot be empty",
                    "suggestedFix": "Add a valid selector before the opening brace, e.g., 'body {' instead of just ' {'",
                    "severity": "error"
                }
            ],
            "totalIssues": 1,
            "errors": 1,
            "warnings": 0,
            "validationBranch": "validation-1765896273",
            "message": "Validation complete: 1 issue(s) found"
        }
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_info)
        
        # Verify user has access to project
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user.id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Validate files
        if not validation_request.files or len(validation_request.files) == 0:
            raise HTTPException(status_code=400, detail="No files provided for validation")
        
        # Convert Pydantic models to dicts
        files_data = [{"name": f.name, "value": f.value} for f in validation_request.files]
        
        # Run validation
        validation_service = ValidationService()
        result = validation_service.validate_files(
            project_uid=project_uid,
            files=files_data,
            db=db,
            user_id=user.id
        )
        
        # Check for errors
        if not result.get("success", False):
            raise HTTPException(
                status_code=400,
                detail=result.get("message", "Validation failed")
            )
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error validating project files: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@router.post("/{project_uid}/auto-fix", response_model=AutoFixResponse)
async def auto_fix_validation_issues(
    project_uid: str,
    auto_fix_request: AutoFixRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Auto-fix validation issues using AI-assisted fixing.
    
    Takes validation issues and branch name from the validate endpoint and automatically 
    generates fixes using LLM. The pipeline:
    
    1. Fetches all files from the validation branch (already has user's changes)
    2. Strips all secrets and replaces with ENV_* placeholders
    3. Generates fixes using LLM with validation issues (no real secrets sent)
    4. Normalizes LLM output into unified diff patches
    5. Validates patches for safety (no protected files, no inline secrets)
    6. Applies patches and re-validates
    7. Runs up to 3 attempts until validation passes
    
    All attempts, prompts, patches, and validation results are logged for audit.
    
    Safety features:
    - Real secrets never sent to LLM (replaced with placeholders)
    - Protected files cannot be modified (node_modules, .git, .env, etc.)
    - Patches validated before application
    - All activity logged for audit trail
    
    Args:
        project_uid: Unique identifier of the project
        auto_fix_request: Request with validation issues and validation branch name
    
    Returns:
        AutoFixResponse: Auto-fix results with all attempts and final status
        
    Example Response (Success):
        {
            "success": true,
            "attempts": [
                {
                    "attemptNumber": 1,
                    "success": true,
                    "patches": [
                        {
                            "filePath": "client/src/App.css",
                            "patch": "@@ -8,7 +8,7 @@\\n   box-sizing: border-box;\\n }\\n \\n- {\\n+body {\\n   font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Roboto', 'Oxygen',\\n     'Ubuntu', 'Cantarell', 'Fira Sans', 'Droid Sans', 'Helvetica Neue',\\n     sans-serif;",
                            "hunks": 1
                        }
                    ],
                    "validationResult": {
                        "totalIssues": 0,
                        "errors": 0,
                        "warnings": 0
                    },
                    "error": null,
                    "timestamp": "2025-12-16T14:45:43.657768"
                }
            ],
            "finalAttempt": 1,
            "fixApplied": true,
            "message": "Auto-fix succeeded on attempt 1. All validation issues resolved.",
            "secretsStripped": 2
        }
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_info)
        
        # Verify user has access to project
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user.id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Validate input
        if not auto_fix_request.validationIssues or len(auto_fix_request.validationIssues) == 0:
            raise HTTPException(status_code=400, detail="No validation issues provided")
        
        if not auto_fix_request.validationBranch:
            raise HTTPException(status_code=400, detail="No validation branch provided")
        
        # Convert Pydantic models to dicts
        validation_issues = [issue.dict() for issue in auto_fix_request.validationIssues]
        
        # Run auto-fix
        validation_service = ValidationService()
        result = validation_service.auto_fix_issues(
            project_uid=project_uid,
            validation_issues=validation_issues,
            validation_branch=auto_fix_request.validationBranch,
            db=db,
            user_id=user.id
        )
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error auto-fixing validation issues: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")