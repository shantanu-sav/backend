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
from pydantic import BaseModel
from typing import Optional
from app.schemas.v1.domain import PublishRequest

# Use existing deployer and GitHub service
from deployment.vcl.robust_vercel_deployer import VercelDeployer
from app.services.v1.github_service import github_service

from app.core.constants import DEPLOYMENT_TYPE_SAV, DEPLOYMENT_TYPE_EXTERNAL, DEPLOYMENT_TYPE_CASE


router = APIRouter(prefix="/deploy", tags=["Deploy"])

# Request schema for publish endpoint

# Initialize deployer once
try:
    vercel_deployer = VercelDeployer(token=settings.vercel_token, team_id=settings.vercel_team_id)
except Exception as e:
    print(f"Warning: Could not initialize Vercel deployer: {e}")
    vercel_deployer = None


@router.post("/projects/{project_uid}/publish")
async def publish_to_production(
    project_uid: str,
    request_body: PublishRequest,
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
    5. Handle domain configuration based on deployment type:
       - 'case': Deploy only, return Vercel URL
       - 'sav': Deploy + connect domain + auto DNS setup, return domain URL
       - 'external': Deploy + connect domain, return DNS instructions for manual setup
    
    Request Body:
    - type: Deployment type ('case', 'sav', or 'external')
    - domain_name (optional): Required for 'sav' and 'external' types
    """
    logger = logging.getLogger(__name__)
    logger.info(f"Starting publish to production workflow with type: {request_body.type}")
    
    # Validate domain_name is provided for sav and external types
    if request_body.type in [DEPLOYMENT_TYPE_SAV, DEPLOYMENT_TYPE_EXTERNAL] and not request_body.domain_name:
        raise HTTPException(
            status_code=400,
            detail=f"domain_name is required when type is '{request_body.type}'"
        )
    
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
        
        # Step 2: Publish dev to main using GitHub API (fast, no local clone)
        merge_result = await github_service.publish_to_main_async(
            project_uid=project_uid,
            source_branch="development",
            target_branch="main"
        )
        
        if not merge_result.get("success"):
            logger.error(f"GitHub API merge failed for project {project_uid}: {merge_result.get('error')}")
            raise HTTPException(
                status_code=400, 
                detail=f"Failed to merge dev to main: {merge_result.get('error')}"
            )
        
        logger.info(f"✅ GitHub API merge successful for project {project_uid}")
        
        # Step 3: Deploy to Vercel using deploy_vercel_project
        vercel_project_name = f"{GITHUB_REPO_PREFIX}{project_uid}"
        # branch_tracking_result = vercel_deployer.add_branch_tracking(
        #         project_name=vercel_project_name,
        #         branch_name="main"
        #     )
        # logger.info(f"Branch tracking added for main branch in project {vercel_project_name}: {branch_tracking_result}")
        
        
        # try:
        #     branch_tracking_result = vercel_deployer.add_branch_tracking(
        #         project_name=vercel_project_name,
        #         branch_name="main"
        #     )
        #     logger.info(f"Branch tracking added for main branch in project {vercel_project_name}: {branch_tracking_result}")
        #     # Get repo_id from Vercel project
        #     logger.info(f"Retrieving git info for Vercel project {vercel_project_name}")
        #     git_info = vercel_deployer.get_project_git_info(vercel_project_name)
        #     logger.info(f"Retrieved git info for project {project_uid}: {git_info}")    
        #     if not git_info or not git_info.get("repoId"):
        #         logger.error(f"Could not get repo_id for project {project_uid}")
        #         raise HTTPException(
        #             status_code=500,
        #             detail="GitHub repository not linked to Vercel project. Please link the repository first."
        #         )
            
        #     repo_id = git_info.get("repoId")
        #     logger.info(f"Deploying to Vercel with repo_id: {repo_id}")
            
        #     # Get commit SHA from merge result to ensure exact version deployment
        #     commit_sha = merge_result.get("commit_sha") or merge_result.get("commit_hash")
        #     logger.info(f"Deploying commit SHA: {commit_sha}")
            
        #     # Deploy using deploy_vercel_project with commit SHA
        #     result = vercel_deployer.deploy_vercel_project(
        #         project_name=vercel_project_name,
        #         repo_id=repo_id,
        #         branch="main",
        #         commit_sha=commit_sha  # Ensure exact commit is deployed
        #     )
            
        #     logger.info(f"Vercel deployment created for project {project_uid}: deployment_id={result.get('deployment_id')}")
            
        #     # Wait for deployment to complete
        #     deployment_id = result.get("deployment_id")
        #     if deployment_id:
        #         logger.info(f"Waiting for deployment {deployment_id} to complete...")
        #         deployment_status_result = vercel_deployer.wait_for_deployment(deployment_id, timeout=600)
        #         deployment_status = deployment_status_result.get("status")
        #         deployment_url = deployment_status_result.get("url")
        #     else:
        #         raise HTTPException(
        #             status_code=500,
        #             detail="Deployment created but no deployment ID returned"
        #         )
            
        # except HTTPException:
        #     raise
        # except Exception as deploy_error:
        #     logger.error(f"Vercel deployment failed for project {project_uid}: {str(deploy_error)}")
        #     raise HTTPException(
        #         status_code=500,
        #         detail=f"Vercel deployment failed: {str(deploy_error)}"
        #     )
        
        # # Step 4: Validate deployment result
        # if not deployment_status:
        #     raise HTTPException(
        #         status_code=500,
        #         detail="Invalid deployment result: missing status"
        #     )
        
        
        try:
            deployment_info = vercel_deployer.get_latest_production_deployment(vercel_project_name)
            
            if not deployment_info.get("success"):
                logger.error(f"No production deployment found for project {project_uid}")
                raise HTTPException(
                    status_code=404,
                    detail=f"No production deployment found: {deployment_info.get('error')}"
                )
            
            deployment_url = deployment_info.get("url")
            deployment_status = deployment_info.get("state")
            logger.info(f"deployment_status:-{deployment_status}- deployment_url:-{deployment_url}-")
            deployment_id = deployment_info.get("id")
            
            # Ensure https:// prefix
            if deployment_url and not deployment_url.startswith("http"):
                deployment_url = f"https://{deployment_url}"
                
        except HTTPException:
            raise
        except Exception as deploy_error:
            logger.error(f"Vercel deployment failed for project {project_uid}: {str(deploy_error)}")
            raise HTTPException(
                status_code=500,
                detail=f"Vercel deployment failed: {str(deploy_error)}"
            )
        # Step 5: Handle domain management based on deployment type
        domain_info = None
        final_url = deployment_url  # Default to Vercel deployment URL
        
        # Type 'case': Deploy only, no domain configuration
        if request_body.type == DEPLOYMENT_TYPE_CASE:
            logger.info(f"Type is 'case' - returning deployment URL only for project {project_uid}")
            final_url = deployment_url
        
        # Type 'sav': Deploy + connect domain + automatic DNS record creation
        elif request_body.type == DEPLOYMENT_TYPE_SAV and request_body.domain_name and deployment_status == "READY":
            try:
                logger.info(f"Type is 'sav' - processing domain {request_body.domain_name} with auto DNS for project {project_uid}")
                
                # Add domain to project
                domain_result = vercel_deployer.add_domain_to_project(
                    project_name=f"{GITHUB_REPO_PREFIX}{project_uid}",
                    domain_name=request_body.domain_name
                )
                
                # Get domain DNS configuration
                dns_config = vercel_deployer.get_domain_config(request_body.domain_name)
                
                # Extract A record values (IP addresses) from recommendedIPv4
                a_values = []
                recommended_ipv4 = dns_config.get("recommendedIPv4", [])
                for recommendation in recommended_ipv4:
                    values = recommendation.get("value", [])
                    a_values.extend(values)
                
                # Fallback to aValues if recommendedIPv4 is empty
                if not a_values:
                    a_values = dns_config.get("aValues", [])
                
                logger.info(f"Extracted IP addresses for {request_body.domain_name}: {a_values}")
                
                # Create DNS records using the domain microservice
                dns_creation_result = None
                if a_values:
                    try:
                        logger.info(f"Creating DNS records for {request_body.domain_name} with A values: {a_values}")
                        dns_creation_result = vercel_deployer.create_dns_records(
                            domain_name=request_body.domain_name,
                            a_values=a_values,
                            domain_service_url=settings.domain_microservice_url,
                            api_key=settings.internal_api_key
                        )
                        logger.info(f"DNS records creation completed: {dns_creation_result.get('successful_records')}/{dns_creation_result.get('total_records')} successful")
                    except Exception as dns_error:
                        logger.error(f"DNS records creation failed: {str(dns_error)}")
                        dns_creation_result = {
                            "error": str(dns_error),
                            "all_successful": False
                        }
                
                # Set final URL to domain URL
                final_url = f"https://{request_body.domain_name}"
                
                domain_info = {
                    "domain_name": request_body.domain_name,
                    "domain_type": DEPLOYMENT_TYPE_SAV,
                    "domain_added": True,
                    "domain_production_url": f"https://{request_body.domain_name}"
                }
                
                logger.info(f"SAV domain {request_body.domain_name} processed successfully")
                
            except Exception as domain_error:
                logger.error(f"SAV domain processing failed for {request_body.domain_name}: {str(domain_error)}")
                domain_info = {
                    "domain_name": request_body.domain_name,
                    "domain_type": DEPLOYMENT_TYPE_SAV,
                    "domain_added": False,
                    "error": str(domain_error)
                }
                # Keep final_url as deployment_url on domain failure
        
        # Type 'external': Deploy + connect domain + return manual DNS instructions
        elif request_body.type == DEPLOYMENT_TYPE_EXTERNAL and request_body.domain_name and deployment_status == "READY":
            try:
                logger.info(f"Type is 'external' - processing domain {request_body.domain_name} with manual DNS for project {project_uid}")
                
                # Add domain to project
                domain_result = vercel_deployer.add_domain_to_project(
                    project_name=f"{GITHUB_REPO_PREFIX}{project_uid}",
                    domain_name=request_body.domain_name
                )
                
                # Get domain DNS configuration
                dns_config = vercel_deployer.get_domain_config(request_body.domain_name)
                
                # Extract A record values (IP addresses) from recommendedIPv4
                a_values = []
                recommended_ipv4 = dns_config.get("recommendedIPv4", [])
                for recommendation in recommended_ipv4:
                    values = recommendation.get("value", [])
                    a_values.extend(values)
                
                # Fallback to aValues if recommendedIPv4 is empty
                if not a_values:
                    a_values = dns_config.get("aValues", [])
                
                logger.info(f"Extracted IP addresses for external domain {request_body.domain_name}: {a_values}")
                
                # Set final URL to domain URL
                final_url = f"https://{request_body.domain_name}"
                
                # For external domains, return DNS instructions for manual setup
                domain_info = {
                    "domain_name": request_body.domain_name,
                    "domain_type": DEPLOYMENT_TYPE_EXTERNAL,
                    "domain_added": True,
                    "manual_dns_setup_required": True,
                    "dns_instructions": {
                        "message": "Please add the following DNS records to your domain registrar:",
                        "records": [
                            {
                                "type": "A",
                                "name": "@",
                                "value": ip,
                                "proxy": "disable"
                            } for ip in a_values
                        ]
                    },
                    "domain_production_url": f"https://{request_body.domain_name}"
                }

                logger.info(f"External domain {request_body.domain_name} processed successfully with IP addresses: {a_values}")

            except Exception as external_domain_error:
                logger.error(f"External domain processing failed for {request_body.domain_name}: {str(external_domain_error)}")
                domain_info = {
                    "domain_name": request_body.domain_name,
                    "domain_type": DEPLOYMENT_TYPE_EXTERNAL,
                    "domain_added": False,
                    "error": str(external_domain_error)
                }

        # Step 6: Update database with all deployment and domain information
        try:
            # Get or create production deployment record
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
                project.published_url = final_url
                project.published_at = func.now()
                
                prod_deployment.status = DeploymentStatus.DEPLOYED
                prod_deployment.prod_url = final_url
                prod_deployment.last_commit_hash = merge_result.get("commit_hash")
                prod_deployment.last_commit_message = merge_result.get("commit_message")
                prod_deployment.deployed_at = func.now()
                
                db.commit()
                logger.info(f"Database updated successfully for project {project_uid}")
                logger.info(f"Published URL: {final_url}")
                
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
        
        # Return response based on deployment status and type
        success_message = "Published successfully!" if deployment_status == "READY" else "Deployment in progress"
        
        response_data = {
            "success": True,
            "project_id": project.id,
            "deployment_type": request_body.type,
            "merge_status": merge_result.get("message", "Merged successfully"),
            "deployment_status": deployment_status,
            "production_url": final_url,
            "deployment_id": deployment_id,
            "commit_hash": merge_result.get("commit_hash"),
            "message": success_message
        }
        
        # Add domain info to response if domain was processed
        if domain_info:
            response_data["domain"] = domain_info
        
        return response_data
        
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