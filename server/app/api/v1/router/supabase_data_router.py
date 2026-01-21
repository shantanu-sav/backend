"""
Supabase Data API routes for retrieving Supabase project information
"""
import logging
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from app.models.database import get_db
from app.core.security import verify_token
from app.schemas.v1.supabase import (
    SupabaseProjectDataResponse,
    SupabaseProjectBranchInfo,
    SupabaseProjectNotFoundResponse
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
        logger.info(f"Request by user: {user_info.get('email', 'unknown')}")
        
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
