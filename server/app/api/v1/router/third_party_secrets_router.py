"""
Third-Party Secrets Management API Router

Endpoints for managing third-party integration secrets stored in HashiCorp Vault.
Environment is automatically determined from ENVIRONMENT variable.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List
import logging
import os

from app.models.database import get_db
from app.models.project import Project
from app.models.third_party_data import ThirdPartyData
from app.core.constants import GITHUB_REPO_PREFIX
from app.schemas.v1.third_party_secrets import (
    ThirdPartySecretCreate,
    ThirdPartySecretUpdate,
    ThirdPartySecretResponse,
    ThirdPartySecretDetail,
    ThirdPartySecretsListResponse,
    DeleteSecretRequest,
    SecretOperationResponse,
    ThirdPartyDataResponse,
    ThirdPartyServicesResponse
)
from app.services.v1.third_party_vault_service import third_party_vault_service
from app.services.v1.third_party_deployment_service import third_party_deployment_service
from app.services.v1.chat_history_service import ChatHistoryService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/vibe/third-party/secrets", tags=["Third-Party Secrets"])


@router.post("/{project_uid}", response_model=ThirdPartyServicesResponse, status_code=status.HTTP_201_CREATED)
async def store_third_party_secrets(
    project_uid: str,
    secret_data: ThirdPartySecretCreate,
    db: Session = Depends(get_db)
):
    """
    Store third-party integration data and secrets.
    
    Stores service metadata in database and actual secret values in HashiCorp Vault.
    Handles both single and multiple third-party services.
    
    **Request Body:**
    ```json
    {
        "third_party": [
            {
                "service_name": "Firebase (Client)",
                "env_variables": {"VITE_FIREBASE_API_KEY": "akash123", "VITE_FIREBASE_AUTH_DOMAIN": "akash123"},
                "deployment_target": "frontend"
            },
            {
                "service_name": "Stripe",
                "env_variables": {"STRIPE_SECRET_KEY": "sk_test_xxx", "STRIPE_PUBLIC_KEY": "pk_test_xxx"},
                "deployment_target": "backend"
            }
        ]
    }
    ```
    
    **Response (201 Created):**
    ```json
    {
        "project_uid": "zd97w0",
        "total_count": 2,
        "services": [
            {
                "id": 1,
                "project_uid": "zd97w0",
                "service_name": "Firebase (Client)",
                "env_variables": {...},
                "deployment_target": "frontend",
                "created_at": "2026-01-16T10:00:00Z",
                "updated_at": "2026-01-16T10:00:00Z"
            }
        ]
    }
    ```
    """
    try:
        # Verify project exists
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project with UID {project_uid} not found"
            )
        
        all_secrets = {}  # Collect all secrets for Vault
        services_metadata = []  # Store metadata for database operations
        
        # Step 1: Collect all data and secrets
        for service_data in secret_data.third_party:
            # Prepare metadata for database
            metadata = {}
            
            # Handle env_variables - can be list or dict
            if isinstance(service_data.env_variables, dict):
                # Collect actual values for Vault
                all_secrets.update(service_data.env_variables)
                # Store keys in metadata
                metadata["env_variable_keys"] = list(service_data.env_variables.keys())
            else:
                # Just keys provided
                metadata["env_variable_keys"] = service_data.env_variables
            
            services_metadata.append({
                "service_name": service_data.service_name,
                "metadata": metadata,
                "deployment_target": service_data.deployment_target
            })
        
        # Step 2: Store secrets in Vault FIRST
        if all_secrets:
            vault_result = third_party_vault_service.store_secrets(
                project_uid=project_uid,
                secrets=all_secrets
            )
            if vault_result.get('success'):
                    logger.info(f"✅ Stored {len(all_secrets)} secrets in Vault for project {project_uid}")
        
        # Step 3: Store metadata in database AFTER successful Vault storage
        stored_services = []
        for service_info in services_metadata:
            # Check if service already exists for this project
            existing = db.query(ThirdPartyData).filter(
                ThirdPartyData.project_uid == project_uid,
                ThirdPartyData.service_name == service_info["service_name"]
            ).first()
            
            if existing:
                # Update existing
                existing.env_variables = service_info["metadata"]
                existing.deployment_target = service_info["deployment_target"]
                db.commit()
                db.refresh(existing)
                stored_services.append(existing)
            else:
                # Create new
                new_service = ThirdPartyData(
                    project_uid=project_uid,
                    service_name=service_info["service_name"],
                    env_variables=service_info["metadata"],
                    deployment_target=service_info["deployment_target"]
                )
                db.add(new_service)
                db.commit()
                db.refresh(new_service)
                stored_services.append(new_service)
        
        logger.info(
            f"✅ Stored {len(stored_services)} third-party services for project {project_uid}"
        )
        
        # Step 4: Deploy secrets to respective platforms
        deployment_results = []
        for service_info, stored_service in zip(services_metadata, stored_services):
            deployment_target = service_info["deployment_target"]
            
            # Get secrets for this specific service
            service_secrets = {}
            if isinstance(secret_data.third_party[services_metadata.index(service_info)].env_variables, dict):
                service_secrets = secret_data.third_party[services_metadata.index(service_info)].env_variables
            
            if service_secrets:  # Only deploy if there are actual secret values
                logger.info(f"🚀 Deploying secrets for {service_info['service_name']} to {deployment_target}")
                
                try:
                    # Determine proper app/project name based on deployment target
                    if deployment_target == "backend":
                        # Fly.io backend: backend-{project_uid}
                        app_or_project_name = f"backend-{project_uid}-development"
                    elif deployment_target == "frontend":
                        # Vercel frontend: {GITHUB_REPO_PREFIX}{project_uid}
                        app_or_project_name = f"{GITHUB_REPO_PREFIX}{project_uid}"
                    else:  # both
                        # Use both naming conventions (will be handled in deploy_secrets_by_target)
                        app_or_project_name = {
                            "backend": f"backend-{project_uid}-development",
                            "frontend": f"{GITHUB_REPO_PREFIX}{project_uid}"
                        }
                    
                    deploy_result = third_party_deployment_service.deploy_secrets_by_target(
                        deployment_target=deployment_target,
                        app_or_project_name=app_or_project_name,
                        secrets=service_secrets
                    )
                    deployment_results.append({
                        "service_name": service_info["service_name"],
                        "deployment_target": deployment_target,
                        "frontend_deployment_url": deploy_result.get("deployment_url"),
                        "result": deploy_result
                    })
                    
                    if deploy_result.get('success'):
                        logger.info(f"✅ Successfully deployed {service_info['service_name']} to {deployment_target}")
                    else:
                        logger.warning(f"⚠️ Deployment failed for {service_info['service_name']}: {deploy_result.get('error')}")
                        
                except Exception as deploy_error:
                    logger.error(f"❌ Deployment error for {service_info['service_name']}: {str(deploy_error)}")
                    deployment_results.append({
                        "service_name": service_info["service_name"],
                        "deployment_target": deployment_target,
                        "result": {"success": False, "error": str(deploy_error)}
                    })
        
        # Build response services with deployment URLs
        response_services = []
        for stored_service in stored_services:
            service_data = ThirdPartyDataResponse.from_orm(stored_service)
            
            # Find matching deployment result to add frontend URL
            for deploy_result in deployment_results:
                if deploy_result["service_name"] == stored_service.service_name:
                    # Add frontend deployment URL if available
                    deployment_url = deploy_result.get("frontend_deployment_url")
                    if deployment_url:
                        service_data.frontend_deployment_url = deployment_url
                    break
            
            response_services.append(service_data)
        
        response = ThirdPartyServicesResponse(
            project_uid=project_uid,
            services=response_services,
            total_count=len(response_services)
        )
        
        # Add deployment results to response metadata if any deployments were attempted
        if deployment_results:
            logger.info(f"📊 Deployment summary: {len([r for r in deployment_results if r['result'].get('success')])} successful, {len([r for r in deployment_results if not r['result'].get('success')])} failed")
        
        # Save secret metadata (keys only, not values) to existing chat history
        try:
            saved_count = 0
            for service_info in services_metadata:
                # Create a string message for each secret key
                secret_keys = service_info["metadata"].get("env_variable_keys", [])
                service_name = service_info["service_name"]
                deployment_target = service_info["deployment_target"]
                
                # Format: Simple, non-technical message
                secret_messages = [
                    f"{key} has been successfully added to {service_name}"
                    for key in secret_keys
                ]
                
                secret_metadata = "\n".join(secret_messages)
                
                # Only updates existing chat history records, doesn't create new ones
                success = ChatHistoryService.save_secret_metadata(
                    project_id=project.id,  # Use project.id (integer) not project_uid (string)
                    user_id=project.creator_id,
                    secret_data=secret_metadata
                )
                if success:
                    saved_count += 1
            
            if saved_count > 0:
                logger.info(f"💾 Saved {saved_count} secret metadata to existing chat history for project {project_uid}")
            else:
                logger.info(f"ℹ️ No existing chat history found for project {project_uid} - secrets stored but not in chat history")
        except Exception as chat_error:
            # Don't fail the request if chat history save fails
            logger.warning(f"⚠️ Failed to save secret metadata to chat history: {chat_error}")
        
        return response
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error storing third-party data: {str(e)}")
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store third-party data: {str(e)}"
        )


@router.get("/{project_uid}", response_model=ThirdPartyServicesResponse)
async def list_third_party_services(
    project_uid: str,
    db: Session = Depends(get_db)
):
    """
    List all third-party services configured for a project.
    
    Returns service metadata from database (does not return secret values).
    Use GET /{project_uid}/secrets to retrieve actual secret values from Vault.
    
    **Request:** No body required
    
    **Response (200 OK):**
    ```json
    {
        "project_uid": "zd97w0",
        "total_count": 2,
        "services": [
            {
                "id": 1,
                "project_uid": "zd97w0",
                "service_name": "Firebase (Client)",
                "env_variables": {...},
                "deployment_target": "frontend",
                "created_at": "2026-01-16T10:00:00Z",
                "updated_at": "2026-01-16T10:00:00Z"
            }
        ]
    }
    ```
    
    **Error Response (404):**
    ```json
    {
        "detail": "Project with UID zd97w0 not found"
    }
    ```
    """
    try:
        # Verify project exists
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project with UID {project_uid} not found"
            )
        
        # Get all third-party services for this project
        services = db.query(ThirdPartyData).filter(
            ThirdPartyData.project_uid == project_uid
        ).all()
        
        return ThirdPartyServicesResponse(
            project_uid=project_uid,
            services=[ThirdPartyDataResponse.from_orm(s) for s in services],
            total_count=len(services)
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing third-party services: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list third-party services: {str(e)}"
        )


@router.get("/{project_uid}/secrets", response_model=ThirdPartySecretsListResponse)
async def list_third_party_secrets(
    project_uid: str,
    db: Session = Depends(get_db)
):
    """
    List all secret keys from Vault for a project (does not return actual values).
    
    Returns only the key names from Vault, not the secret values.
    Use GET /{project_uid}/details to retrieve actual values.
    
    **Request:** No body required
    
    **Response (200 OK):**
    ```json
    {
        "project_uid": "zd97w0",
        "environment": "development",
        "secret_keys": [
            "STRIPE_SECRET_KEY",
            "STRIPE_PUBLIC_KEY",
            "GITHUB_TOKEN",
            "SUPABASE_URL"
        ],
        "vault_path": "vibe-dev/zd97w0"
    }
    ```
    
    **Error Response (404):**
    ```json
    {
        "detail": "Project with UID zd97w0 not found"
    }
    ```
    """
    try:
        # Verify project exists
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project with UID {project_uid} not found"
            )
        
        # List secret keys from Vault
        secret_keys = third_party_vault_service.list_secret_keys(project_uid)
        current_env = third_party_vault_service.current_environment
        vault_path = third_party_vault_service._get_vault_path(project_uid)
        
        return ThirdPartySecretsListResponse(
            project_uid=project_uid,
            environment=current_env,
            secret_keys=secret_keys,
            vault_path=vault_path
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing secrets: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list secrets: {str(e)}"
        )


@router.get("/{project_uid}/details", response_model=ThirdPartySecretDetail)
async def get_third_party_secrets(
    project_uid: str,
    db: Session = Depends(get_db)
):
    """
    Retrieve actual secret values for a project.
    
    **WARNING:** This endpoint returns actual secret values.
    Use with caution and ensure proper authentication.
    
    **Request:** No body required
    
    **Response (200 OK):**
    ```json
    {
        "environment": "development",
        "secrets": {
            "STRIPE_SECRET_KEY": "sk_test_xxx",
            "STRIPE_PUBLIC_KEY": "pk_test_xxx",
            "GITHUB_TOKEN": "ghp_xxx",
            "SUPABASE_URL": "https://xxx.supabase.co"
        }
    }
    ```
    
    **Error Response (404 - Project not found):**
    ```json
    {
        "detail": "Project with UID zd97w0 not found"
    }
    ```
    
    **Error Response (404 - No secrets):**
    ```json
    {
        "detail": "Secrets not found in Vault for project zd97w0"
    }
    ```
    """
    try:
        # Verify project exists
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project with UID {project_uid} not found"
            )
        
        # Retrieve secrets from Vault
        secrets = third_party_vault_service.retrieve_secrets(project_uid=project_uid)
        
        if not secrets:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Secrets not found in Vault for project {project_uid}"
            )
        
        return ThirdPartySecretDetail(
            environment=third_party_vault_service.current_environment,
            secrets=secrets
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrieving secrets: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve secrets: {str(e)}"
        )


@router.patch("/{project_uid}", response_model=SecretOperationResponse)
async def update_third_party_secrets(
    project_uid: str,
    secret_update: ThirdPartySecretUpdate,
    db: Session = Depends(get_db)
):
    """
    Update existing secrets (merge with existing values).
    
    Merges new secrets with existing ones:
    - New keys are added
    - Existing keys are overwritten with new values
    - Keys not included are preserved
    
    **Request Body:**
    ```json
    {
        "secrets": {
            "STRIPE_WEBHOOK_SECRET": "whsec_xxx",
            "GITHUB_TOKEN": "ghp_new_token_xxx"
        }
    }
    ```
    
    **Response (200 OK):**
    ```json
    {
        "success": true,
        "message": "Secrets updated successfully",
        "project_uid": "zd97w0",
        "environment": "development",
        "vault_path": "vibe-dev/zd97w0"
    }
    ```
    
    **Error Response (404):**
    ```json
    {
        "detail": "Project with UID zd97w0 not found"
    }
    ```
    """
    try:
        # Verify project exists
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project with UID {project_uid} not found"
            )
        
        # Update secrets in Vault
        vault_result = third_party_vault_service.update_secrets(
            project_uid=project_uid,
            new_secrets=secret_update.secrets
        )
        
        logger.info(f"✅ Updated secrets in {vault_result['environment']} for project {project_uid}")
        
        return SecretOperationResponse(
            success=True,
            message="Secrets updated successfully",
            project_uid=project_uid,
            environment=vault_result['environment'],
            vault_path=vault_result["vault_path"]
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating secrets: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update secrets: {str(e)}"
        )


@router.delete("/{project_uid}", response_model=SecretOperationResponse)
async def delete_third_party_secrets(
    project_uid: str,
    delete_request: DeleteSecretRequest = None,
    db: Session = Depends(get_db)
):
    """
    Delete specific secret keys or all secrets for a project.
    
    **Behavior:**
    - With body: Deletes only specified keys
    - Without body: Deletes all secrets for the project
    
    **Request Body (Delete specific keys):**
    ```json
    {
        "secret_keys": [
            "STRIPE_WEBHOOK_SECRET",
            "OLD_API_KEY"
        ]
    }
    ```
    
    **Request Body (Delete all secrets):**
    No body or null
    
    **Response (200 OK - Specific keys deleted):**
    ```json
    {
        "success": true,
        "message": "Specific secrets deleted",
        "project_uid": "zd97w0",
        "environment": "development"
    }
    ```
    
    **Response (200 OK - All secrets deleted):**
    ```json
    {
        "success": true,
        "message": "All secrets deleted",
        "project_uid": "zd97w0",
        "environment": "development"
    }
    ```
    
    **Error Response (404):**
    ```json
    {
        "detail": "Project with UID zd97w0 not found"
    }
    ```
    """
    try:
        # Verify project exists
        project = db.query(Project).filter(Project.project_uid == project_uid).first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project with UID {project_uid} not found"
            )
        
        # Delete from Vault
        secret_keys = delete_request.secret_keys if delete_request else None
        vault_result = third_party_vault_service.delete_secrets(
            project_uid=project_uid,
            secret_keys=secret_keys
        )
        
        message = "Specific secrets deleted" if secret_keys else "All secrets deleted"
        logger.info(f"✅ {message} in {vault_result['environment']} for project {project_uid}")
        
        return SecretOperationResponse(
            success=True,
            message=message,
            project_uid=project_uid,
            environment=vault_result['environment']
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting secrets: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete secrets: {str(e)}"
        )