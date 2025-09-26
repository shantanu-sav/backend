from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session
from app.core.security import verify_token
from app.models.database import get_db
from app.services.v1.git_service import git_service
from app.services.v1.github_service import github_service
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe", tags=["Git Operations"])

@router.get("/github/test")
async def test_github_connection():
    """Test GitHub API connection - minimal endpoint for testing"""
    try:
        # Simple test - check if we can reach GitHub API
        import requests
        from app.core.config import settings
        
        # Show current configuration
        config_info = {
            "github_username": settings.github_username,
            "github_repo_prefix": settings.github_repo_prefix,
            "token_configured": bool(settings.github_token),
            "token_length": len(settings.github_token) if settings.github_token else 0
        }
        
        # Test basic GitHub API connectivity
        response = requests.get("https://api.github.com", timeout=10)
        
        if response.status_code == 200:
            # Test if our token is valid (if configured)
            if github_service.token:
                auth_test = requests.get(
                    "https://api.github.com/user", 
                    headers=github_service.headers,
                    timeout=10
                )
                
                if auth_test.status_code == 200:
                    user_data = auth_test.json()
                    return {
                        "status": "success",
                        "github_api": "connected",
                        "authentication": "valid",
                        "username": user_data.get("login", "unknown"),
                        "message": "GitHub API is fully connected and authenticated",
                        "config": config_info
                    }
                else:
                    return {
                        "status": "partial",
                        "github_api": "connected",
                        "authentication": "failed",
                        "error": "Token authentication failed",
                        "message": "GitHub API is reachable but token is invalid",
                        "config": config_info
                    }
            else:
                return {
                    "status": "partial",
                    "github_api": "connected",
                    "authentication": "not_configured",
                    "message": "GitHub API is reachable but no token configured",
                    "config": config_info
                }
        else:
            return {
                "status": "failed",
                "github_api": "unreachable",
                "error": f"HTTP {response.status_code}",
                "message": "Cannot reach GitHub API",
                "config": config_info
            }
            
    except requests.exceptions.Timeout:
        return {
            "status": "failed",
            "github_api": "timeout",
            "error": "Request timeout",
            "message": "GitHub API request timed out"
        }
    except Exception as e:
        logger.error(f"GitHub connection test failed: {e}")
        return {
            "status": "failed",
            "github_api": "error",
            "error": str(e),
            "message": "GitHub API connection test failed"
        }

@router.get("/status/{project_uid}")
async def get_git_status(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get Git status for a project"""
    try:
        # Validate project access
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found or access denied")
        
        # Get Git status
        result = await git_service.get_git_status_async(project_uid)
        
        return {
            "project_uid": project_uid,
            "git_status": result
        }
        
    except Exception as e:
        logger.error(f"Git status error for {project_uid}: {e}")
        raise HTTPException(status_code=500, detail="Failed to get Git status")

@router.post("/rollback/{project_uid}/{commit_hash}")
async def rollback_project(
    project_uid: str,
    commit_hash: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Rollback project to a specific commit"""
    try:
        # Validate project access
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found or access denied")
        
        # Perform rollback
        result = await git_service.rollback_to_commit_async(project_uid, commit_hash)
        
        if not result['success']:
            raise HTTPException(status_code=400, detail=result.get('error', 'Rollback failed'))
        
        return {
            "project_uid": project_uid,
            "rollback": result
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Git rollback error for {project_uid}: {e}")
        raise HTTPException(status_code=500, detail="Failed to rollback project")