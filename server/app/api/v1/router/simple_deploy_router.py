"""
Simple Vercel Deployment Router
Uses existing VercelDeployer from streaming service
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.sql import func
from sqlalchemy.exc import SQLAlchemyError
from app.core.security import verify_token
from app.models.database import get_db
from app.services.v1.project_service import ProjectService
from app.services.v1.user_service import UserService
from app.core.config import settings
from app.core.constants import STATIC_FILES_PATH
from app.models.deployment import Deployment, DeploymentType, DeploymentStatus
import logging
from app.core.constants import GITHUB_REPO_PREFIX

# Use existing deployer and git service
from deployment.vcl.robust_vercel_deployer import VercelDeployer
from app.services.v1.git_service import git_service

router = APIRouter(prefix="/deploy", tags=["Deploy"])

# Initialize deployer once
try:
    vercel_deployer = VercelDeployer(token=settings.vercel_token, team_id=settings.vercel_team_id)
except Exception as e:
    print(f"Warning: Could not initialize Vercel deployer: {e}")
    vercel_deployer = None


@router.post("/projects/{project_uid}/publish")
async def publish_to_production(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Publish to production: merge dev to main branch and deploy to Vercel production
    
    This implements the complete publish workflow:
    1. Get project and validate user access
    2. Merge dev branch into main branch  
    3. Deploy main branch to Vercel production (replaces previous production)
    4. Update project and deployment tracking in database
    """
    logger = logging.getLogger(__name__)
    logger.info("Starting publish to production workflow")
    if not vercel_deployer:
        raise HTTPException(status_code=500, detail="Vercel deployer not available")
    
    # Start database transaction
    try:
        # Step 1: Get project and validate access
        project_service = ProjectService(db)
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        logger.info(f"User {user_id} initiating publish for project {project_uid} {user_info}")
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        logger.info(f"Starting publish workflow for project {project_uid}")
        
        # Step 2: Merge dev branch to main branch first
        merge_result = await git_service.merge_branch_async(
            project_uid=project_uid,
            source_branch="development",
            target_branch="main"
        )
        
        if not merge_result.get("success"):
            logger.error(f"Git merge failed for project {project_uid}: {merge_result.get('error')}")
            raise HTTPException(
                status_code=400, 
                detail=f"Failed to merge dev to main: {merge_result.get('error')}"
            )
        
        logger.info(f"Git merge successful for project {project_uid}")
        
        # Step 3: Deploy to Vercel using deploy_vercel_project
        vercel_project_name = f"{GITHUB_REPO_PREFIX}{project_uid}"
        
        try:
            # Get repo_id from Vercel project
            git_info = vercel_deployer.get_project_git_info(vercel_project_name)
            
            if not git_info or not git_info.get("repoId"):
                logger.error(f"Could not get repo_id for project {project_uid}")
                raise HTTPException(
                    status_code=500,
                    detail="GitHub repository not linked to Vercel project. Please link the repository first."
                )
            
            repo_id = git_info.get("repoId")
            logger.info(f"Deploying to Vercel with repo_id: {repo_id}")
            
            # Deploy using deploy_vercel_project
            result = vercel_deployer.deploy_vercel_project(
                project_name=vercel_project_name,
                repo_id=repo_id,
                branch="main"
            )
            
            logger.info(f"Vercel deployment created for project {project_uid}: deployment_id={result.get('deployment_id')}")
            
            # Wait for deployment to complete
            deployment_id = result.get("deployment_id")
            if deployment_id:
                logger.info(f"Waiting for deployment {deployment_id} to complete...")
                deployment_status_result = vercel_deployer.wait_for_deployment(deployment_id, timeout=600)
                deployment_status = deployment_status_result.get("status")
                deployment_url = deployment_status_result.get("url")
            else:
                raise HTTPException(
                    status_code=500,
                    detail="Deployment created but no deployment ID returned"
                )
            
        except HTTPException:
            raise
        except Exception as deploy_error:
            logger.error(f"Vercel deployment failed for project {project_uid}: {str(deploy_error)}")
            raise HTTPException(
                status_code=500,
                detail=f"Vercel deployment failed: {str(deploy_error)}"
            )
        
        # Step 4: Validate deployment result
        if not deployment_status:
            raise HTTPException(
                status_code=500,
                detail="Invalid deployment result: missing status"
            )
        
        # Step 5: Update database only after successful deployment
        try:
            # Get or create production deployment record first
            prod_deployment = db.query(Deployment).filter(
                Deployment.project_id == project.id,
                Deployment.deployment_type == DeploymentType.PRODUCTION
            ).first()
            
            if not prod_deployment:
                prod_deployment = Deployment(
                    project_id=project.id,
                    deployment_type=DeploymentType.PRODUCTION
                )
                db.add(prod_deployment)
            
            # Update deployment status based on Vercel result
            if deployment_status == "READY":
                # Success case - update all fields
                project.is_published = True
                project.published_url = deployment_url
                project.published_at = func.now()
                
                prod_deployment.status = DeploymentStatus.DEPLOYED
                prod_deployment.prod_url = deployment_url
                prod_deployment.last_commit_hash = merge_result.get("commit_hash")
                prod_deployment.last_commit_message = merge_result.get("commit_message")
                prod_deployment.deployed_at = func.now()
                
                db.commit()
                logger.info(f"Database updated successfully for project {project_uid}")
                
            elif deployment_status in ["BUILDING", "QUEUED"]:
                # In-progress case - update deployment status but not project published status
                prod_deployment.status = DeploymentStatus.BUILDING
                prod_deployment.last_commit_hash = merge_result.get("commit_hash")
                prod_deployment.last_commit_message = merge_result.get("commit_message")
                
                db.commit()
                logger.info(f"Deployment in progress for project {project_uid}")
                
            else:
                # Failed or unknown status
                prod_deployment.status = DeploymentStatus.FAILED
                prod_deployment.error_message = f"Deployment failed with status: {deployment_status}"
                
                db.commit()
                logger.error(f"Deployment failed for project {project_uid} with status: {deployment_status}")
                
                raise HTTPException(
                    status_code=500,
                    detail=f"Deployment failed with status: {deployment_status}"
                )
        
        except SQLAlchemyError as db_error:
            logger.error(f"Database error for project {project_uid}: {str(db_error)}")
            db.rollback()
            raise HTTPException(
                status_code=500,
                detail=f"Database error during deployment update: {str(db_error)}"
            )
        
        # Return response based on deployment status
        success_message = "Published successfully!" if deployment_status == "READY" else "Deployment in progress"
        
        return {
            "success": True,
            "project_id": project.id,
            "merge_status": merge_result.get("message", "Merged successfully"),
            "deployment_status": deployment_status,
            "production_url": deployment_url,
            "deployment_id": deployment_id,
            "commit_hash": merge_result.get("commit_hash"),
            "message": success_message
        }
        
    except HTTPException:
        # Re-raise HTTPExceptions as-is
        raise
        
    except Exception as e:
        logger.error(f"Unexpected error in publish workflow for project {project_uid}: {str(e)}")
        try:
            db.rollback()
        except Exception as rollback_error:
            logger.error(f"Failed to rollback database transaction: {str(rollback_error)}")
        
        raise HTTPException(status_code=500, detail=f"Deployment failed: {str(e)}")


@router.get("/projects/{project_uid}/status")
async def get_deployment_status(
    project_uid: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get project deployment status including production deployment details
    """
    project_service = ProjectService(db)
    user_service = UserService(db)
    user_id = user_service.get_user_from_user_info(user_info).id
    
    project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Get production deployment details
    from app.models.deployment import Deployment, DeploymentType
    prod_deployment = db.query(Deployment).filter(
        Deployment.project_id == project.id,
        Deployment.deployment_type == DeploymentType.PRODUCTION
    ).first()
    
    return {
        "project_id": project.id,
        "is_published": project.is_published,
        "published_url": project.published_url,
        "published_at": project.published_at.isoformat() if project.published_at else None,
        "production_deployment": {
            "status": prod_deployment.status.value if prod_deployment else None,
            "deployed_at": prod_deployment.deployed_at.isoformat() if prod_deployment and prod_deployment.deployed_at else None,
            "commit_hash": prod_deployment.last_commit_hash if prod_deployment else None,
            "commit_message": prod_deployment.last_commit_message if prod_deployment else None,
            "url": prod_deployment.prod_url if prod_deployment else None
        } if prod_deployment else None
    }