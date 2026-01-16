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
from app.schemas.v1.third_party_secrets import (
    ThirdPartySecretCreate,
    ThirdPartySecretUpdate,
    ThirdPartySecretResponse,
    ThirdPartySecretDetail,
    ThirdPartySecretsListResponse,
    DeleteSecretRequest,
    SecretOperationResponse
)
from app.services.v1.third_party_vault_service import third_party_vault_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/vibe/third-party/secrets", tags=["Third-Party Secrets"])


@router.post("/{project_uid}", response_model=SecretOperationResponse, status_code=status.HTTP_201_CREATED)
async def store_third_party_secrets(
    project_uid: str,
    secret_data: ThirdPartySecretCreate,
    db: Session = Depends(get_db)
):
    """
    Store third-party integration secrets in HashiCorp Vault.
    
    Environment is automatically determined from ENVIRONMENT variable.
    Merges with existing secrets if any exist.
    
    **Request Body:**
    ```json
    {
        "secrets": {
            "STRIPE_SECRET_KEY": "sk_test_xxx",
            "STRIPE_PUBLIC_KEY": "pk_test_xxx",
            "GITHUB_TOKEN": "ghp_xxx",
            "SUPABASE_URL": "https://xxx.supabase.co"
        }
    }
    ```
    
    **Response (201 Created):**
    ```json
    {
        "success": true,
        "message": "Secrets stored successfully in HashiCorp Vault",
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
    
    **Error Response (500):**
    ```json
    {
        "detail": "Failed to store secrets: permission denied"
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
        
        # Store secrets in Vault
        vault_result = third_party_vault_service.store_secrets(
            project_uid=project_uid,
            secrets=secret_data.secrets
        )
        
        logger.info(
            f"✅ Stored {len(secret_data.secrets)} secrets in {vault_result['environment']} "
            f"for project {project_uid}"
        )
        
        return SecretOperationResponse(
            success=True,
            message="Secrets stored successfully in HashiCorp Vault",
            project_uid=project_uid,
            environment=vault_result['environment'],
            vault_path=vault_result["vault_path"]
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error storing secrets: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store secrets: {str(e)}"
        )


@router.get("/{project_uid}", response_model=ThirdPartySecretsListResponse)
async def list_third_party_secrets(
    project_uid: str,
    db: Session = Depends(get_db)
):
    """
    List all secret keys for a project (does not return actual values).
    
    Returns only the key names, not the secret values.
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