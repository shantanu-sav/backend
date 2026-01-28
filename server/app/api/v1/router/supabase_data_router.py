"""  
Supabase Data API routes for retrieving Supabase project information
"""
import logging
from fastapi import APIRouter, Depends, HTTPException, Path, Body
from sqlalchemy.orm import Session
from supabase import create_client, Client

from app.models.database import get_db
from app.core.security import verify_token
from app.core.config import settings
from app.schemas.v1.supabase import (
    SupabaseProjectDataResponse,
    SupabaseProjectBranchInfo,
    SupabaseAuthRequest,
    SupabaseAuthResponse
)
from app.services.v1.supabase_project_pool_service import SupabaseProjectPoolService
from app.services.v1.supabase_db_service import SupabaseDBService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/supabase-data", tags=["supabase-data"])


def get_supabase_pool_service(db: Session = Depends(get_db)) -> SupabaseProjectPoolService:
    """Dependency to get SupabaseProjectPoolService instance"""
    supabase_db_service = SupabaseDBService()
    return SupabaseProjectPoolService(supabase_db_service)


@router.get("/{project_uid}", response_model=SupabaseProjectDataResponse)
async def get_supabase_project_data(
    project_uid: str = Path(..., description="Backend project UID to retrieve Supabase project information for"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    pool_service: SupabaseProjectPoolService = Depends(get_supabase_pool_service)
):
    """
    Retrieve Supabase project information for a given backend project UID.
    
    This endpoint returns:
    - Project UID
    - Project IDs for both main and development branches
    - Decrypted API keys for both branches
    
    **Security Note:**
    The API keys are encrypted at rest using Fernet (symmetric encryption) and are
    decrypted when retrieved through this endpoint. The decrypted keys are returned
    in the response.
    
    Args:
        project_uid: The backend project UID to look up
        db: Database session (injected)
        user_info: Authenticated user information (injected)
        pool_service: Supabase project pool service (injected)
    
    Returns:
        SupabaseProjectDataResponse containing project information for both branches
    
    Raises:
        HTTPException 404: If no Supabase project is allocated to this backend project
        HTTPException 500: If an unexpected error occurs
    """
    try:
        logger.info(f"Retrieving Supabase project data for backend project: {project_uid}")
        
        # Get the Supabase project from the pool
        pool_project = pool_service.get_project_by_backend_uid(db, project_uid)
        
        if not pool_project:
            logger.warning(f"No Supabase project found for backend project: {project_uid}")
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "Supabase project not found",
                    "project_uid": project_uid,
                    "message": "No Supabase project has been allocated to this backend project"
                }
            )
        
        # Extract project IDs
        project_ids = pool_project.supabase_project_id or {}
        main_project_id = project_ids.get('main')
        dev_project_id = project_ids.get('development')
        
        # Extract and decrypt API keys
        encrypted_api_keys = pool_project.api_keys or {}
        decrypted_api_keys = pool_service.decrypt_api_keys(encrypted_api_keys)
        main_api_key = decrypted_api_keys.get('main')
        dev_api_key = decrypted_api_keys.get('development')
        
        # Build the response
        response = SupabaseProjectDataResponse(
            project_uid=pool_project.project_uid,
            main=SupabaseProjectBranchInfo(
                project_id=main_project_id,
                api_key=main_api_key
            ),
            development=SupabaseProjectBranchInfo(
                project_id=dev_project_id,
                api_key=dev_api_key
            )
        )
        
        logger.info(f"Successfully retrieved and decrypted Supabase project data for {project_uid}")
        logger.info(f"Main project ID: {main_project_id}, Dev project ID: {dev_project_id}")
        
        return response
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error retrieving Supabase project data for {project_uid}: {str(e)}")
        logger.exception(e)
        raise HTTPException(
            status_code=500,
            detail={
                "error": "Internal server error",
                "message": f"An unexpected error occurred while retrieving Supabase project data: {str(e)}"
            }
        )


@router.post("/auth/login", response_model=SupabaseAuthResponse)
async def supabase_auth_login(
    auth_request: SupabaseAuthRequest = Body(...),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
    pool_service: SupabaseProjectPoolService = Depends(get_supabase_pool_service)
):
    """
    Authenticate with branch-specific Supabase instance using default user credentials.
    
    This endpoint:
    1. Retrieves the Supabase project info based on project_uid and branch
    2. Decrypts the API key for the specified branch
    3. Constructs the Supabase URL using the branch project ID
    4. Authenticates using default user credentials from environment
    5. Returns JWT access token and user information
    
    Args:
        auth_request: SupabaseAuthRequest with project_uid and branch
        db: Database session (injected)
        user_info: Authenticated user information (injected)
        pool_service: Supabase project pool service (injected)
    
    Returns:
        SupabaseAuthResponse with access_token, refresh_token, and user info
    
    Raises:
        HTTPException 400: If branch name is invalid
        HTTPException 404: If no Supabase project is found for the project_uid
        HTTPException 401: If authentication fails
        HTTPException 500: If an unexpected error occurs
    """
    try:
        # Validate branch name
        if auth_request.branch not in ['main', 'development']:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "Invalid branch",
                    "message": "Branch must be either 'main' or 'development'"
                }
            )
        
        logger.info(f"Authenticating to Supabase for project: {auth_request.project_uid}, branch: {auth_request.branch}")
        logger.info(f"Request by user: {user_info.get('email', 'unknown')}")
        
        # Get the Supabase project from the pool
        pool_project = pool_service.get_project_by_backend_uid(db, auth_request.project_uid)
        
        if not pool_project:
            logger.warning(f"No Supabase project found for backend project: {auth_request.project_uid}")
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "Supabase project not found",
                    "project_uid": auth_request.project_uid,
                    "message": "No Supabase project has been allocated to this backend project"
                }
            )
        
        # Extract project ID for the specified branch
        project_ids = pool_project.supabase_project_id or {}
        branch_project_id = project_ids.get(auth_request.branch)
        logger.info(f"Branch Project ID: {branch_project_id}")
        if not branch_project_id:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": "Branch project ID not found",
                    "branch": auth_request.branch,
                    "message": f"No project ID found for branch '{auth_request.branch}'"
                }
            )
        
        # Extract and decrypt API key for the specified branch
        encrypted_api_keys = pool_project.api_keys or {}
        decrypted_api_keys = pool_service.decrypt_api_keys(encrypted_api_keys)
        branch_api_key = decrypted_api_keys.get(auth_request.branch)
        logger.info(f"Branch API Key: {branch_api_key}")
        if not branch_api_key:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": "API key not found or decryption failed",
                    "branch": auth_request.branch,
                    "message": f"Could not retrieve API key for branch '{auth_request.branch}'"
                }
            )
        
        # Construct Supabase URL
        supabase_url = f"https://{branch_project_id}.supabase.co"
        logger.info(f"Connecting to Supabase at: {supabase_url}")
        
        # Get default user credentials from environment
        default_email = settings.supabase_default_user_email
        default_password = settings.supabase_default_user_password
        
        if not default_email or not default_password:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": "Configuration error",
                    "message": "Default Supabase user credentials are not configured"
                }
            )
        
        # Create Supabase client for the specific branch
        supabase_client: Client = create_client(supabase_url, branch_api_key)
        
        # Authenticate with default credentials
        logger.info(f"Authenticating with email: {default_email}")
        response = supabase_client.auth.sign_in_with_password({
            "email": default_email,
            "password": default_password
        })
        
        session = response.session
        user = response.user
        
        if not session or not user:
            raise HTTPException(
                status_code=401,
                detail={
                    "error": "Authentication failed",
                    "message": "Invalid credentials or user not found"
                }
            )
        
        logger.info(f"Successfully authenticated to Supabase branch '{auth_request.branch}' for project {auth_request.project_uid}")
        logger.info(f"User ID: {user.id}")
        
        return SupabaseAuthResponse(
            access_token=session.access_token
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error during Supabase authentication: {str(e)}")
        logger.exception(e)
        
        # Check for Supabase-specific auth errors
        error_message = str(e)
        if "Invalid login credentials" in error_message or "invalid" in error_message.lower():
            raise HTTPException(
                status_code=401,
                detail={
                    "error": "Authentication failed",
                    "message": "Invalid email or password"
                }
            )
        
        raise HTTPException(
            status_code=500,
            detail={
                "error": "Internal server error",
                "message": f"An unexpected error occurred during authentication: {str(e)}"
            }
        )

