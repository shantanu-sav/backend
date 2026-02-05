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
from app.models.supabase_project_pool import SupabaseProjectPool
from app.models.third_party_data import ThirdPartyData
import logging
from app.core.constants import GITHUB_REPO_PREFIX
from pydantic import BaseModel
from typing import Optional
from app.schemas.v1.domain import PublishRequest
import asyncio

# Use existing deployer and GitHub service
from deployment.vcl.robust_vercel_deployer import VercelDeployer
from deployment.fly.fly_backend_deployer import FlyBackendDeployer
from app.services.v1.github_service import github_service
from app.services.v1.third_party_vault_service import third_party_vault_service

from app.core.constants import DEPLOYMENT_TYPE_SAV, DEPLOYMENT_TYPE_EXTERNAL, DEPLOYMENT_TYPE_CASE


router = APIRouter(prefix="/deploy", tags=["Deploy"])

# Request schema for publish endpoint

# Initialize deployers once
try:
    vercel_deployer = VercelDeployer(token=settings.vercel_token, team_id=settings.vercel_team_id)
except Exception as e:
    print(f"Warning: Could not initialize Vercel deployer: {e}")
    vercel_deployer = None

try:
    fly_deployer = FlyBackendDeployer()
except Exception as e:
    print(f"Warning: Could not initialize Fly deployer: {e}")
    fly_deployer = None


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
        
        # Step 3: Deploy backend to Fly.io production from GitHub
        backend_url = None
        if fly_deployer:
            try:
                logger.info(f"🚀 Deploying backend to Fly.io production from GitHub for project {project_uid}")
                
                # Get GitHub repository URL from deployment record
                dev_deployment = db.query(Deployment).filter(
                    Deployment.project_id == project.id,
                    Deployment.deployment_type == DeploymentType.DEVELOPMENT
                ).first()
                
                if not dev_deployment or not dev_deployment.github_repo_url:
                    logger.error(f"No GitHub repository URL found for project {project_uid}")
                    raise HTTPException(status_code=404, detail="GitHub repository URL not found in deployment record")
                
                github_repo_url = dev_deployment.github_repo_url
                logger.info(f"Using GitHub repository URL from deployment: {github_repo_url}")
                
                # Generate Fly app name with environment prefix (consistent with GitHub/Vercel naming)
                fly_app_name = f"{GITHUB_REPO_PREFIX}backend-{project_uid}-production"
                logger.info(f"🏷️ Production Fly app name: {fly_app_name}")
                logger.info(f"🌍 Environment prefix: {GITHUB_REPO_PREFIX}")
                
                # Get main branch database URL from Supabase pool
                supabase_project = db.query(SupabaseProjectPool).filter(
                    SupabaseProjectPool.project_uid == project_uid
                ).first()
                
                main_db_url = None
                if supabase_project and supabase_project.connection_config:
                    main_db_url = supabase_project.connection_config.get("main")
                    logger.info(f"Using main branch database URL from Supabase pool for production")
                else:
                    logger.warning(f"No Supabase project found for {project_uid}, production deployment may fail without database")
                
                # Step 3.5: Fetch third-party secrets from database and Vault
                third_party_secrets = {}
                try:
                    logger.info(f"🔐 Fetching third-party integration secrets for project {project_uid}")
                    
                    # Query third-party data records for this project
                    third_party_records = db.query(ThirdPartyData).filter(
                        ThirdPartyData.project_uid == project_uid,
                        ThirdPartyData.deployment_target.in_(['backend'])
                    ).all()
                    
                    if third_party_records:
                        logger.info(f"Found {len(third_party_records)} third-party integration(s) for backend")
                        
                        # Collect all required secret keys from third_party_records
                        required_keys = set()
                        for record in third_party_records:
                            if record.env_variables and isinstance(record.env_variables, dict):
                                # Extract keys from env_variable_keys array
                                keys = record.env_variables.get('env_variable_keys', [])
                                if isinstance(keys, list):
                                    required_keys.update(keys)
                                    logger.info(f"Service '{record.service_name}' requires keys: {keys}")
                                else:
                                    logger.warning(f"⚠️ Invalid env_variable_keys format for service '{record.service_name}'")
                        
                        if required_keys:
                            logger.info(f"Total required keys from third-party integrations: {list(required_keys)}")
                            
                            # Retrieve secrets from Vault for this project
                            vault_secrets = third_party_vault_service.retrieve_secrets(project_uid=project_uid)
                            
                            if vault_secrets:
                                logger.info(f"Retrieved {len(vault_secrets)} total secrets from Vault")
                                
                                # Filter: only include keys that are in required_keys
                                filtered_secrets = {}
                                for key in required_keys:
                                    if key in vault_secrets:
                                        filtered_secrets[key] = vault_secrets[key]
                                        logger.info(f"✅ Matched secret key: {key}")
                                    else:
                                        logger.warning(f"⚠️ Required key '{key}' not found in Vault for project {project_uid}")
                                
                                if filtered_secrets:
                                    third_party_secrets.update(filtered_secrets)
                                    logger.info(f"✅ Using {len(filtered_secrets)} matched secrets from Vault")
                                else:
                                    logger.warning(f"⚠️ No matching secrets found in Vault for required keys")
                            else:
                                logger.warning(f"⚠️ No secrets found in Vault for project {project_uid}")
                                for key in required_keys:
                                    logger.warning(f"⚠️ Missing required key in Vault: {key}")
                        else:
                            logger.warning(f"⚠️ No environment variables defined in third-party records")
                    else:
                        logger.info(f"No third-party integrations configured for backend deployment")
                        
                except Exception as tp_error:
                    logger.error(f"❌ Error fetching third-party secrets: {str(tp_error)}")
                    # Don't fail deployment, continue without third-party secrets
                    logger.warning(f"⚠️ Continuing deployment without third-party secrets")
                
                # Deploy from GitHub main branch (already merged)
                fly_result = fly_deployer.deploy_from_github(
                    github_url=github_repo_url,
                    app_name=fly_app_name,
                    branch="main",  # Deploy from main branch after merge
                    backend_folder="backend",
                    environment="production",
                    database_url=main_db_url,
                    third_party_secrets=third_party_secrets  # Pass third-party secrets to deployer
                )
                
                if fly_result.get('success'):
                    backend_url = fly_result.get('app_url')
                    logger.info(f"✅ Backend deployed to Fly.io: {backend_url}")
                    
                    # Update project with production backend URL
                    if hasattr(project, 'backend_prod_url'):
                        project.backend_prod_url = backend_url
                    
                    # Get or create production deployment record and update backend URL
                    try:
                        prod_deployment = db.query(Deployment).filter(
                            Deployment.project_id == project.id,
                            Deployment.deployment_type == DeploymentType.PRODUCTION
                        ).first()
                        
                        if prod_deployment:
                            logger.info(f"Updating existing production deployment record with backend URL")
                            # Update existing production deployment with backend URL
                            if hasattr(prod_deployment, 'backend_prod_url'):
                                prod_deployment.backend_prod_url = backend_url
                        else:
                            logger.info(f"Creating new production deployment record with backend URL")
                            # Create new production deployment record
                            prod_deployment = Deployment(
                                project_id=project.id,
                                deployment_type=DeploymentType.PRODUCTION,
                                status=DeploymentStatus.DEPLOYED
                            )
                            if hasattr(prod_deployment, 'backend_prod_url'):
                                prod_deployment.backend_prod_url = backend_url
                            db.add(prod_deployment)
                        
                        db.commit()
                        logger.info(f"✅ Production deployment record updated with backend URL")
                    except Exception as deploy_update_error:
                        logger.error(f"❌ Failed to update deployment record: {str(deploy_update_error)}")
                        db.rollback()
                else:
                    logger.error(f"❌ Fly.io deployment failed: {fly_result.get('error')}")
                    # Don't fail the whole publish, continue with frontend
                    
            except Exception as fly_error:
                logger.error(f"❌ Error deploying backend to Fly.io: {str(fly_error)}")
                # Don't fail the whole publish, continue with frontend
        
        # Step 4: Set production environment variable in Vercel
        vercel_project_name = f"{GITHUB_REPO_PREFIX}{project_uid}"
        
        if backend_url and vercel_deployer:
            try:
                logger.info(f"🔧 Setting VITE_API_URL={backend_url} for production in Vercel")
                vercel_deployer.upsert_environment_variable(
                    project_name=vercel_project_name,
                    key="VITE_API_URL",
                    value=backend_url,
                    target=["production"]  # Only for production
                )
                logger.info(f"✅ Production environment variable set in Vercel")
                
            except Exception as env_error:
                logger.error(f"❌ Failed to set Vercel environment variable: {str(env_error)}")
                # Don't fail the whole publish
        
        # Step 4.5: Set third-party secrets for frontend in Vercel
        if vercel_deployer:
            try:
                logger.info(f"🔐 Fetching third-party integration secrets for frontend deployment")
                
                # Query third-party data records for frontend
                frontend_third_party_records = db.query(ThirdPartyData).filter(
                    ThirdPartyData.project_uid == project_uid,
                    ThirdPartyData.deployment_target.in_(['frontend'])
                ).all()
                
                if frontend_third_party_records:
                    logger.info(f"Found {len(frontend_third_party_records)} third-party integration(s) for frontend")
                    
                    # Collect all required secret keys from third_party_records
                    frontend_required_keys = set()
                    for record in frontend_third_party_records:
                        if record.env_variables and isinstance(record.env_variables, dict):
                            # Extract keys from env_variable_keys array
                            keys = record.env_variables.get('env_variable_keys', [])
                            if isinstance(keys, list):
                                frontend_required_keys.update(keys)
                                logger.info(f"Frontend service '{record.service_name}' requires keys: {keys}")
                            else:
                                logger.warning(f"⚠️ Invalid env_variable_keys format for frontend service '{record.service_name}'")
                    
                    if frontend_required_keys:
                        logger.info(f"Total required frontend keys from third-party integrations: {list(frontend_required_keys)}")
                        
                        # Retrieve secrets from Vault for this project
                        frontend_vault_secrets = third_party_vault_service.retrieve_secrets(project_uid=project_uid)
                        
                        if frontend_vault_secrets:
                            logger.info(f"Retrieved {len(frontend_vault_secrets)} total secrets from Vault for frontend")
                            
                            # Filter: only include keys that are in required_keys
                            filtered_frontend_secrets = {}
                            for key in frontend_required_keys:
                                if key in frontend_vault_secrets:
                                    filtered_frontend_secrets[key] = frontend_vault_secrets[key]
                                    logger.info(f"✅ Matched frontend secret key: {key}")
                                else:
                                    logger.warning(f"⚠️ Required frontend key '{key}' not found in Vault for project {project_uid}")
                            
                            if filtered_frontend_secrets:
                                logger.info(f"🔧 Setting {len(filtered_frontend_secrets)} third-party secrets in Vercel for production")
                                
                                # Set each secret as Vercel environment variable
                                for secret_key, secret_value in filtered_frontend_secrets.items():
                                    try:
                                        vercel_deployer.upsert_environment_variable(
                                            project_name=vercel_project_name,
                                            key=secret_key,
                                            value=secret_value,
                                            target=["production"]
                                        )
                                        logger.info(f"✅ Set frontend secret: {secret_key}")
                                    except Exception as secret_error:
                                        logger.error(f"❌ Failed to set frontend secret {secret_key}: {str(secret_error)}")
                                
                                logger.info(f"✅ Frontend third-party secrets configured in Vercel")
                            else:
                                logger.warning(f"⚠️ No matching frontend secrets found in Vault for required keys")
                        else:
                            logger.warning(f"⚠️ No secrets found in Vault for frontend deployment")
                            for key in frontend_required_keys:
                                logger.warning(f"⚠️ Missing required frontend key in Vault: {key}")
                    else:
                        logger.warning(f"⚠️ No environment variables defined in frontend third-party records")
                else:
                    logger.info(f"No third-party integrations configured for frontend deployment")
                    
            except Exception as frontend_tp_error:
                logger.error(f"❌ Error fetching frontend third-party secrets: {str(frontend_tp_error)}")
                # Don't fail deployment, continue without frontend third-party secrets
                logger.warning(f"⚠️ Continuing deployment without frontend third-party secrets")
        
        # Step 5: Get the latest production deployment info from Vercel with retry logic
        max_retries = 30
        retry_delay = 2  # seconds
        deployment_info = None
        deployment_url = None
        deployment_status = None
        deployment_id = None
        
        logger.info(f"⏳ Polling Vercel for deployment to reach READY state (max {max_retries} retries)...")
        
        for attempt in range(1, max_retries + 1):
            try:
                deployment_info = vercel_deployer.get_latest_production_deployment(vercel_project_name)
                print(f"vercel deployment info: {deployment_info}")
                
                if not deployment_info.get("success"):
                    logger.warning(f"Attempt {attempt}/{max_retries}: No production deployment found - {deployment_info.get('error')}")
                    if attempt < max_retries:
                        await asyncio.sleep(retry_delay)
                        continue
                    else:
                        logger.error(f"Failed to get deployment info after {max_retries} attempts")
                        raise HTTPException(
                            status_code=404,
                            detail=f"No production deployment found: {deployment_info.get('error')}"
                        )
                
                deployment_url = deployment_info.get("url")
                deployment_status = deployment_info.get("state")
                deployment_id = deployment_info.get("id")
                
                logger.info(f"Attempt {attempt}/{max_retries}: deployment_status={deployment_status}, deployment_url={deployment_url}")
                
                # If deployment is ready, break the retry loop
                if deployment_status == "READY":
                    logger.info(f"✅ Deployment reached READY state on attempt {attempt}")
                    break
                
                # If still building/queued, retry
                if deployment_status in ["BUILDING", "QUEUED"]:
                    if attempt < max_retries:
                        logger.info(f"Deployment still {deployment_status}, retrying in {retry_delay}s...")
                        await asyncio.sleep(retry_delay)
                        continue
                    else:
                        logger.warning(f"Max retries reached, deployment still in {deployment_status} state")
                        break
                
                # Unknown status - log and continue
                logger.warning(f"Unknown deployment status: {deployment_status}")
                if attempt < max_retries:
                    await asyncio.sleep(retry_delay)
                    continue
                else:
                    break
                    
            except HTTPException:
                raise
            except Exception as deploy_error:
                logger.warning(f"Attempt {attempt}/{max_retries}: Error fetching deployment info - {str(deploy_error)}")
                if attempt < max_retries:
                    await asyncio.sleep(retry_delay)
                    continue
                else:
                    logger.error(f"Vercel deployment polling failed after {max_retries} attempts: {str(deploy_error)}")
                    raise HTTPException(
                        status_code=500,
                        detail=f"Vercel deployment polling failed: {str(deploy_error)}"
                    )
        
        # Validate we got deployment info after all retries
        if not deployment_info or not deployment_info.get("success"):
            logger.error(f"Failed to retrieve valid deployment info for project {project_uid}")
            raise HTTPException(
                status_code=500,
                detail="Failed to retrieve deployment information from Vercel"
            )
        
        # Log the current deployment status before redeployment check
        logger.info(f"📊 Current deployment status before redeployment: status={deployment_status}, id={deployment_id}")
        
        # Step 5.5: Trigger redeployment to apply environment variable changes
        redeploy_result = None
        if deployment_status == "READY" and deployment_id:
            try:
                logger.info(f"🔄 Triggering redeployment to apply environment variable changes for deployment {deployment_id}")
                redeploy_result = vercel_deployer.redeploy_deployment(
                    deployment_id=deployment_id,
                    project_name=vercel_project_name,
                    target="production"
                )
                print(f"redeploy result: {redeploy_result}")
                
                if redeploy_result.get("success"):
                    new_deployment_id = redeploy_result.get("id")
                    logger.info(f"✅ Redeployment triggered successfully. New deployment ID: {new_deployment_id}")
                    
                    # Poll the new deployment until it's READY
                    logger.info(f"⏳ Polling new deployment {new_deployment_id} for READY state...")
                    for attempt in range(1, max_retries + 1):
                        try:
                            new_deployment_info = vercel_deployer.get_deployment_status(new_deployment_id)
                            logger.info(f"new deployment info: {new_deployment_info}")
                            new_status = new_deployment_info.get("status")  # get_deployment_status returns "status" key
                            
                            logger.info(f"Attempt {attempt}/{max_retries}: New deployment status={new_status}")
                            
                            if new_status == "READY":
                                logger.info(f"✅ New deployment reached READY state")
                                # Update all deployment variables with new deployment info
                                deployment_url = new_deployment_info.get("url")
                                deployment_status = new_status
                                deployment_id = new_deployment_id
                                break
                            
                            if new_status in ["BUILDING", "QUEUED", "INITIALIZING"]:
                                if attempt < max_retries:
                                    await asyncio.sleep(retry_delay)
                                    continue
                                else:
                                    logger.warning(f"Max retries reached, new deployment still in {new_status} state")
                                    break
                            
                            if new_status in ["ERROR", "CANCELED"]:
                                logger.error(f"New deployment failed with status: {new_status}")
                                break
                            
                        except Exception as poll_error:
                            logger.warning(f"Attempt {attempt}/{max_retries}: Error polling new deployment - {str(poll_error)}")
                            if attempt < max_retries:
                                await asyncio.sleep(retry_delay)
                                continue
                            else:
                                logger.error(f"Failed to poll new deployment after {max_retries} attempts")
                                break
                else:
                    logger.warning(f"Redeployment failed: {redeploy_result.get('error')}")
                    
            except Exception as redeploy_error:
                logger.error(f"❌ Error triggering redeployment: {str(redeploy_error)}")
                # Don't fail the whole publish, continue with existing deployment
        else:
            if deployment_status != "READY":
                logger.warning(f"⚠️ Skipping redeployment: deployment status is '{deployment_status}' (expected 'READY')")
            elif not deployment_id:
                logger.warning(f"⚠️ Skipping redeployment: no deployment_id available")
            else:
                logger.warning(f"⚠️ Skipping redeployment: unknown reason (status={deployment_status}, id={deployment_id})")
        
        # Ensure https:// prefix
        if deployment_url and not deployment_url.startswith("http"):
            deployment_url = f"https://{deployment_url}"
        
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
    