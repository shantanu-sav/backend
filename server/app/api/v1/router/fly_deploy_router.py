"""
Fly.io Backend Deployment Router
Handles backend application deployment to Fly.io
"""

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from pydantic import BaseModel
from typing import Optional
import logging

from app.core.security import verify_token
from app.models.database import get_db
from app.services.v1.project_service import ProjectService
from app.services.v1.user_service import UserService
from app.models.deployment import Deployment, DeploymentType, DeploymentStatus
from app.core.config import settings

# Import Fly deployer
from deployment.fly.fly_backend_deployer import FlyBackendDeployer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/fly", tags=["Fly Deployment"])


# Request/Response schemas
class FlyDeployRequest(BaseModel):
    """Request schema for Fly deployment"""
    branch: Optional[str] = "main"
    backend_folder: Optional[str] = "backend"
    environment: Optional[str] = "production"


class FlyDeployResponse(BaseModel):
    """Response schema for Fly deployment"""
    success: bool
    message: str
    app_name: Optional[str] = None
    app_url: Optional[str] = None
    deployment_id: Optional[int] = None
    error: Optional[str] = None


# Initialize deployer
try:
    fly_deployer = FlyBackendDeployer(
        fly_api_token=settings.fly_api_token,
        github_token=settings.repo_token
    )
except Exception as e:
    logger.warning(f"Could not initialize Fly deployer: {e}")
    fly_deployer = None


@router.post("/projects/{project_uid}/deploy", response_model=FlyDeployResponse)
async def deploy_backend_to_fly(
    project_uid: str,
    request_body: FlyDeployRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Deploy backend application to Fly.io from GitHub repository.
    
    This endpoint:
    1. Validates project and user access
    2. Gets GitHub repository URL from project
    3. Clones repository and deploys backend folder to Fly.io
    4. Creates/updates deployment record in database
    
    Args:
        project_uid: Project unique identifier
        request_body: Deployment configuration
            - branch: Git branch to deploy (default: main)
            - backend_folder: Folder containing backend code (default: backend)
            - environment: Deployment environment (development/staging/production)
        
    Returns:
        Deployment result with app URL and status
    """
    logger.info(f"🚀 Starting Fly.io deployment for project {project_uid}")
    
    # Validate deployer is available
    if not fly_deployer:
        raise HTTPException(
            status_code=500,
            detail="Fly.io deployer not available. Please configure FLY_API_TOKEN."
        )
    
    try:
        # Step 1: Get project and validate access
        project_service = ProjectService(db)
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        logger.info(f"✅ Project found: {project.name} (ID: {project.id})")
        
        # Step 2: Get GitHub repository URL
        # Try to get from deployment record first
        deployment = db.query(Deployment).filter(
            Deployment.project_id == project.id
        ).first()
        
        github_url = None
        if deployment and deployment.github_repo_url:
            github_url = deployment.github_repo_url
            logger.info(f"📦 Found GitHub URL in deployment: {github_url}")
        else:
            # Build GitHub URL from settings and project_uid
            github_username = settings.github_username
            repo_prefix = settings.github_repo_prefix
            repo_name = f"{repo_prefix}{project_uid}"
            github_url = f"https://github.com/{github_username}/{repo_name}.git"
            logger.info(f"📦 Constructed GitHub URL: {github_url}")
        
        # Step 3: Generate Fly app name
        app_name = f"{project_uid}-backend-{request_body.environment}".lower()
        logger.info(f"🏷️ Fly app name: {app_name}")
        
        # Step 4: Create or update deployment record
        # if not deployment:
        #     deployment = Deployment(
        #         project_id=project.id,
        #         deployment_type=DeploymentType.PRODUCTION if request_body.environment == "production" else DeploymentType.STAGING,
        #         status=DeploymentStatus.BUILDING,
        #         github_repo_url=github_url
        #     )
        #     db.add(deployment)
        #     db.flush()
        #     logger.info(f"✅ Created deployment record (ID: {deployment.id})")
        # else:
        #     deployment.status = DeploymentStatus.BUILDING
        #     deployment.github_repo_url = github_url
        #     db.flush()
        #     logger.info(f"✅ Updated deployment record (ID: {deployment.id})")
        
        # db.commit()
        
        # Step 5: Deploy to Fly.io (synchronous for now)
        logger.info(f"🚀 Starting deployment to Fly.io...")
        deploy_result = fly_deployer.deploy_from_github(
            github_url=github_url,
            app_name=app_name,
            branch=request_body.branch,
            backend_folder=request_body.backend_folder,
            environment=request_body.environment
        )
        
        # Step 6: Return deployment result
        if deploy_result['success']:
            logger.info(f"✅ Deployment successful: {deploy_result['app_url']}")
            
            return FlyDeployResponse(
                success=True,
                message="Backend deployed successfully to Fly.io",
                app_name=app_name,
                app_url=deploy_result['app_url'],
                deployment_id=deployment.id if deployment else None
            )
        else:
            logger.error(f"❌ Deployment failed: {deploy_result.get('error')}")
            
            return FlyDeployResponse(
                success=False,
                message="Deployment failed",
                app_name=app_name,
                deployment_id=deployment.id if deployment else None,
                error=deploy_result.get('error', 'Unknown error')
            )
        
    except HTTPException:
        raise
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"❌ Database error: {e}")
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
    except Exception as e:
        logger.error(f"❌ Deployment error: {e}")
        raise HTTPException(status_code=500, detail=f"Deployment error: {str(e)}")


@router.get("/projects/{project_uid}/deployment-status")
async def get_deployment_status(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get backend deployment status for a project.
    
    Args:
        project_uid: Project unique identifier
        
    Returns:
        Deployment status and URLs
    """
    try:
        # Get project and validate access
        project_service = ProjectService(db)
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Get deployment record
        deployment = db.query(Deployment).filter(
            Deployment.project_id == project.id
        ).first()
        
        if not deployment:
            return {
                "success": True,
                "deployment_exists": False,
                "message": "No deployment found for this project"
            }
        
        return {
            "success": True,
            "deployment_exists": True,
            "deployment_id": deployment.id,
            "status": deployment.status.value,
            "deployment_type": deployment.deployment_type.value,
            "github_repo_url": deployment.github_repo_url,
            "dev_url": deployment.dev_connection_string,
            "prod_url": deployment.prod_connection_string,
            "last_commit": deployment.last_commit_message,
            "git_status": deployment.git_status
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Error getting deployment status: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/projects/{project_uid}/deployment")
async def delete_fly_deployment(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Delete Fly.io deployment (marks as inactive in database).
    Note: This does not delete the Fly.io app itself - that must be done via flyctl.
    
    Args:
        project_uid: Project unique identifier
        
    Returns:
        Success status
    """
    try:
        # Get project and validate access
        project_service = ProjectService(db)
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Get deployment record
        deployment = db.query(Deployment).filter(
            Deployment.project_id == project.id
        ).first()
        
        if not deployment:
            raise HTTPException(status_code=404, detail="No deployment found")
        
        # Mark as inactive
        deployment.status = DeploymentStatus.INACTIVE
        db.commit()
        
        logger.info(f"✅ Marked deployment {deployment.id} as inactive")
        
        return {
            "success": True,
            "message": "Deployment marked as inactive",
            "note": "To delete the Fly.io app, run: flyctl apps destroy <app-name>"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"❌ Error deleting deployment: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))
