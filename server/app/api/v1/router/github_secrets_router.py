from fastapi import APIRouter, HTTPException, Depends, Body
from sqlalchemy.orm import Session
from app.core.security import verify_token
from app.models.database import get_db
from app.services.v1.github_service import github_service
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService
from app.schemas.v1.github_secrets import (
    CreateSecretRequest,
    UpdateSecretRequest,
    DeleteSecretRequest,
    ListSecretsResponse,
    SecretOperationResponse
)
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe/github/secrets", tags=["GitHub Secrets"])


@router.post("/create", response_model=SecretOperationResponse)
async def create_secret(
    request: CreateSecretRequest,
    db: Session = Depends(get_db),
    user_data: dict = Depends(verify_token)
):
    """
    Create a new secret in the GitHub repository
    
    **Request Body:**
    ```json
    {
        "project_uid": "h7cajm",
        "secret_name": "DATABASE_URL",
        "secret_value": "postgresql://user:password@localhost:5432/mydb"
    }
    ```
    
    **Success Response (200):**
    ```json
    {
        "success": true,
        "secret_name": "DATABASE_URL",
        "action": "created",
        "message": "Secret 'DATABASE_URL' created successfully",
        "error": null
    }
    ```
    
    **Error Responses:**
    - 401: Unauthorized - Invalid or missing JWT token
    - 403: Forbidden - User doesn't have access to this project
    - 404: Not Found - Project not found
    - 500: Internal Server Error - GitHub API error or server error
    
    Args:
        request: CreateSecretRequest containing project_uid, secret_name, and secret_value
        
    Returns:
        SecretOperationResponse with success status and details
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_data)
        user_id = user.id
        
        project_uid = request.project_uid
        
        # Verify project ownership
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Create the secret
        result = await github_service.update_repository_secret_async(
            project_uid=project_uid,
            secret_name=request.secret_name,
            secret_value=request.secret_value
        )
        
        if result["success"]:
            return SecretOperationResponse(
                success=True,
                secret_name=result.get("secret_name"),
                action=result.get("action", "created"),
                message=result.get("message")
            )
        else:
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to create secret"))
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating secret: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/update", response_model=SecretOperationResponse)
async def update_secret(
    request: UpdateSecretRequest,
    db: Session = Depends(get_db),
    user_data: dict = Depends(verify_token)
):
    """
    Update an existing secret in the GitHub repository (creates if doesn't exist)
    
    **Request Body:**
    ```json
    {
        "project_uid": "h7cajm",
        "secret_name": "DATABASE_URL",
        "secret_value": "postgresql://user:newpassword@localhost:5432/mydb"
    }
    ```
    
    **Success Response (200):**
    ```json
    {
        "success": true,
        "secret_name": "DATABASE_URL",
        "action": "updated",
        "message": "Secret 'DATABASE_URL' updated successfully",
        "error": null
    }
    ```
    
    **Error Responses:**
    - 401: Unauthorized - Invalid or missing JWT token
    - 403: Forbidden - User doesn't have access to this project
    - 404: Not Found - Project not found
    - 500: Internal Server Error - GitHub API error or server error
    
    Args:
        request: UpdateSecretRequest containing project_uid, secret_name, and secret_value
        
    Returns:
        SecretOperationResponse with success status and details
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_data)
        user_id = user.id
        
        project_uid = request.project_uid
        
        # Verify project ownership
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Update the secret (same method as create - GitHub API treats them the same)
        result = await github_service.update_repository_secret_async(
            project_uid=project_uid,
            secret_name=request.secret_name,
            secret_value=request.secret_value
        )
        
        if result["success"]:
            return SecretOperationResponse(
                success=True,
                secret_name=result.get("secret_name"),
                action=result.get("action", "updated"),
                message=result.get("message")
            )
        else:
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to update secret"))
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating secret: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/delete", response_model=SecretOperationResponse)
async def delete_secret(
    request: DeleteSecretRequest,
    db: Session = Depends(get_db),
    user_data: dict = Depends(verify_token)
):
    """
    Delete a secret from the GitHub repository
    
    **Request Body:**
    ```json
    {
        "project_uid": "h7cajm",
        "secret_name": "DATABASE_URL"
    }
    ```
    
    **Success Response (200):**
    ```json
    {
        "success": true,
        "secret_name": "DATABASE_URL",
        "message": "Secret deleted successfully",
        "action": null,
        "error": null
    }
    ```
    
    **Error Responses:**
    - 401: Unauthorized - Invalid or missing JWT token
    - 403: Forbidden - User doesn't have access to this project
    - 404: Not Found - Project or secret not found
    - 500: Internal Server Error - GitHub API error or server error
    
    Args:
        request: DeleteSecretRequest containing project_uid and secret_name
        
    Returns:
        SecretOperationResponse with success status and details
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_data)
        user_id = user.id
        
        project_uid = request.project_uid
        
        # Verify project ownership
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Delete the secret
        result = await github_service.delete_repository_secret_async(
            project_uid=project_uid,
            secret_name=request.secret_name
        )
        
        if result["success"]:
            return SecretOperationResponse(
                success=True,
                secret_name=result.get("secret_name"),
                message=result.get("message")
            )
        else:
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to delete secret"))
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting secret: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/list/{project_uid}", response_model=ListSecretsResponse)
async def list_secrets(
    project_uid: str,
    db: Session = Depends(get_db),
    user_data: dict = Depends(verify_token)
):
    """
    List all secrets for a GitHub repository
    
    **URL Parameters:**
    - project_uid: Project unique identifier (e.g., "h7cajm")
    
    **Example Request:**
    ```
    GET /vibe/github/secrets/list/h7cajm
    Headers:
        Authorization: Bearer <your_jwt_token>
    ```
    
    **Success Response (200):**
    ```json
    {
        "success": true,
        "secrets": [
            {
                "name": "DATABASE_URL",
                "created_at": "2024-01-15T10:30:00Z",
                "updated_at": "2024-01-16T14:22:00Z"
            },
            {
                "name": "API_KEY",
                "created_at": "2024-01-15T10:35:00Z",
                "updated_at": "2024-01-15T10:35:00Z"
            },
            {
                "name": "JWT_SECRET",
                "created_at": "2024-01-15T11:00:00Z",
                "updated_at": "2024-01-15T11:00:00Z"
            }
        ],
        "total_count": 3,
        "error": null
    }
    ```
    
    **Note:** Secret values are never returned by this endpoint (GitHub API limitation).
    Only secret names and timestamps are available.
    
    **Error Responses:**
    - 401: Unauthorized - Invalid or missing JWT token
    - 403: Forbidden - User doesn't have access to this project
    - 404: Not Found - Project not found
    - 500: Internal Server Error - GitHub API error or server error
    
    Args:
        project_uid: Project unique identifier
        
    Returns:
        ListSecretsResponse with list of secrets (names only, not values)
    """
    try:
        # Get user from JWT token
        user_service = UserService(db)
        user = user_service.get_user_from_user_info(user_data)
        user_id = user.id
        
        # Verify project ownership
        project_service = ProjectService(db)
        project = project_service.get_project_by_uid(project_uid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # List secrets
        result = await github_service.list_repository_secrets_async(project_uid=project_uid)
        
        if result["success"]:
            return ListSecretsResponse(
                success=True,
                secrets=result.get("secrets", []),
                total_count=result.get("total_count", 0)
            )
        else:
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to list secrets"))
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing secrets: {e}")
        raise HTTPException(status_code=500, detail=str(e))
