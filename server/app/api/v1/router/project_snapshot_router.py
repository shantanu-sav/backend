"""
Project Snapshot Router - Clean and reliable snapshot creation API
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import Optional
import logging

from app.core.security import verify_token
from app.models.database import get_db
from app.schemas.v1.snapshot import (
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    DeleteSnapshotResponse,
    ListSnapshotsResponse,
    SnapshotHealthResponse,
    RestoreSnapshotRequest,
    RestoreSnapshotResponse
)
from app.models.snapshot import SnapshotTrigger
from app.services.v1.project_snapshot_service import get_snapshot_service
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/vibe/snapshots", tags=["Project Snapshots"])


@router.post("/create", response_model=CreateSnapshotResponse)
async def create_project_snapshot(
    request: CreateSnapshotRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Create a clean, reliable project snapshot
    
    - **project_uid**: Project unique identifier
    - **snapshot_name**: Human-readable name for the snapshot
    - **trigger**: What triggered this snapshot (USER_ACTION, SYSTEM_AUTO, DEPLOYMENT)
    
    Creates:
    1. New Git backup branch (dev_backup_X)
    2. Captures chat history from database
    3. Captures context from memory service
    4. Saves snapshot record
    """
    try:
        logger.info(f"📸 Snapshot creation request: {request.snapshot_name} for {request.project_uid}")
        
        # Get user ID from token
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        logger.info(f"User ID from token: {user_id}")
        
        # Get project and validate access
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(request.project_uid, user_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {request.project_uid} not found or access denied"
            )
        
        
        # Create snapshot using service
        snapshot_service = get_snapshot_service(db)
        snapshot = await snapshot_service.create_snapshot(
            project_id=project.id,
            project_uid=request.project_uid,
            workspace_id=project.workspace_id,
            user_id=user_id,
            snapshot_name=request.snapshot_name.strip(),
            trigger=request.trigger
        )
        
        if not snapshot:
            logger.error(f"❌ Snapshot creation failed for {request.project_uid}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create snapshot"
            )
        
        # Extract chat message count from snapshot data
        chat_messages_count = 0
        if snapshot.chat_history and isinstance(snapshot.chat_history, dict):
            chat_messages_count = snapshot.chat_history.get('total_messages', 0)
        
        logger.info(f"✅ Snapshot created successfully: {snapshot.snapshot_uid}")
        
        return CreateSnapshotResponse(
            success=True,
            message=f"Snapshot '{request.snapshot_name}' created successfully",
            snapshot_uid=snapshot.snapshot_uid,
            snapshot_id=snapshot.id,
            git_branch=snapshot.git_branch,
            chat_messages_count=chat_messages_count,
            thumbnail_base64=snapshot.thumbnail_base64,
            created_at=snapshot.created_at.isoformat() if snapshot.created_at else None
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
        
    except Exception as e:
        logger.error(f"❌ Unexpected error creating snapshot: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during snapshot creation"
        )


@router.get("/{project_uid}", response_model=ListSnapshotsResponse)
async def list_project_snapshots(
    project_uid: str,
    limit: Optional[int] = None,
    offset: Optional[int] = None,
    trigger: Optional[str] = "user_action",
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    List all completed snapshots for a project with optional pagination and filtering
    
    - **project_uid**: Project unique identifier
    - **limit**: Maximum number of snapshots to return (optional, for pagination)
    - **offset**: Number of snapshots to skip (optional, for pagination)
    - **trigger**: Filter by trigger type (default: "user_action", options: "user_action", "system_auto", "deployment", or None for all)
    
    Returns a list of completed snapshots created by the authenticated user for the specified project.
    Snapshots are ordered by creation date (newest first).
    
    **Features**:
    - Shows only completed snapshots (filters out creating/failed snapshots)
    - Filters by trigger type (defaults to user_action only)
    - Shows snapshot metadata (name, status, trigger type)
    - Includes Git branch and commit information
    - Shows chat message counts captured in each snapshot
    - Indicates which snapshots are restorable
    - Tracks restore usage count
    - Optional pagination support
    
    **Security**: Only returns snapshots created by the authenticated user
    """
    try:
        logger.info(f"📋 List snapshots request for project: {project_uid}")
        
        # Get user ID from token
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        logger.info(f"User ID from token: {user_id}")
        
        # Validate project_uid
        if not project_uid or len(project_uid) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Project UID cannot be empty"
            )
        
        # Validate pagination parameters
        if limit is not None and limit <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Limit must be greater than 0"
            )
        
        if offset is not None and offset < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Offset cannot be negative"
            )
        
        # Get project and validate access
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_uid} not found or access denied"
            )
        
        # List snapshots using service
        snapshot_service = get_snapshot_service(db)
        result = await snapshot_service.list_snapshots(
            project_id=project.id,
            project_uid=project_uid,
            user_id=user_id,
            limit=limit,
            offset=offset,
            trigger=trigger
        )
        
        if not result["success"]:
            logger.error(f"❌ Failed to list snapshots for project {project_uid}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=result["message"]
            )
        
        logger.info(f"✅ Listed {result['returned_count']} snapshots (total: {result['total_count']}) for project {project_uid}")
        
        return ListSnapshotsResponse(
            success=True,
            message=result["message"],
            project_uid=project_uid,
            total_count=result["total_count"],
            snapshots=result["snapshots"]
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
        
    except Exception as e:
        logger.error(f"❌ Unexpected error listing snapshots: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during snapshot listing"
        )


@router.delete("/{project_uid}/{snapshot_uid}", response_model=DeleteSnapshotResponse)
async def delete_project_snapshot(
    project_uid: str,
    snapshot_uid: str,
    trigger: SnapshotTrigger = SnapshotTrigger.USER_ACTION,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Delete a project snapshot - removes Git branch and marks database record as deleted
    
    - **project_uid**: Project unique identifier
    - **snapshot_uid**: Unique identifier of the snapshot to delete
    - **trigger**: Trigger type that must match the snapshot's trigger type (default: USER_ACTION)
    
    This will:
    1. Validate project access and ownership
    2. Verify trigger type matches snapshot trigger (safety check)
    3. Delete the Git backup branch (e.g., dev_backup_2)
    4. Mark the snapshot record as DELETED (soft delete)
    5. Set snapshot as non-restorable
    
    **Note**: This is a soft delete - the snapshot record remains in the database 
    but is marked as deleted and becomes non-restorable.
    
    **Security**: 
    - Only the project owner can delete snapshots from their project
    - Trigger type must match the snapshot's original trigger type to prevent accidental deletion
    - This ensures user-created snapshots can't be deleted by system operations and vice versa
    """
    try:
        logger.info(f"🗑️ Delete snapshot request: {snapshot_uid} from project {project_uid}")
        
        # Get user ID from token
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        
        # Call service with validation
        snapshot_service = get_snapshot_service(db)
        result = await snapshot_service.delete_snapshot(
            snapshot_uid=snapshot_uid,
            project_uid=project_uid,
            user_id=user_id,
            trigger=trigger
        )
        
        # Handle failure
        if not result["success"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=result.get("error", "Failed to delete snapshot")
            )
        
        logger.info(f"✅ Snapshot deleted: {snapshot_uid}")
        
        return DeleteSnapshotResponse(
            success=result["success"],
            message=result["message"],
            snapshot_uid=snapshot_uid,
            trigger=trigger,
            git_branch_deleted=result["git_branch_deleted"],
            database_record_deleted=result["database_record_deleted"]
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
        
    except Exception as e:
        logger.error(f"❌ Unexpected error deleting snapshot: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during snapshot deletion"
        )


@router.post("/restore", response_model=RestoreSnapshotResponse)
async def restore_project_snapshot(
    request: RestoreSnapshotRequest,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Restore a project snapshot - complete restoration with deployment
    
    - **project_uid**: Project unique identifier
    - **snapshot_uid**: Snapshot unique identifier to restore
    
    This will:
    1. Validate project access and snapshot ownership
    2. Fetch snapshot data (chat_history and context)
    3. Update chat_history table with restored data
    4. Update memory service with restored context
    5. Merge backup Git branch to development (backup branch takes priority on conflicts)
    6. Update static folder with restored development branch code (same as generate router)
    7. Deploy to Vercel and update preview URL (same as streaming service)
    8. Increment restore count
    
    **Complete Restore Flow**: 
    - Restores chat history and context from snapshot
    - Merges backup Git branch to development branch
    - Updates static folder with latest development branch code
    - Deploys restored project to Vercel preview environment
    - Updates project preview URL for immediate access
    - Provides complete end-to-end restoration experience
    
    **Git Merge Strategy**: 
    - Merges backup branch from snapshot to development branch
    - In case of conflicts, backup branch changes take priority
    - Automatically resolves conflicts and commits the merge
    
    **Deployment**: 
    - Uses Vercel deployer (same as streaming service)
    - Deploys to preview environment
    - Updates project preview URL in database
    - Provides immediate access to restored project
    
    **Security**: Only the project owner can restore snapshots from their project
    """
    try:
        logger.info(f"🔄 Restore snapshot request: {request.snapshot_uid} for project {request.project_uid}")
        
        # Get user ID from token
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        
        # Get project and validate access
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(request.project_uid, user_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {request.project_uid} not found or access denied"
            )
        
        # Restore snapshot using service (with trigger validation)
        snapshot_service = get_snapshot_service(db)
        result = await snapshot_service.restore_snapshot(
            project_id=project.id,
            project_uid=request.project_uid,
            workspace_id=project.workspace_id,
            user_id=user_id,
            snapshot_uid=request.snapshot_uid,
            trigger=request.trigger
        )
        
        if not result or not result["success"]:
            error_message = result.get("error", "Failed to restore snapshot") if result else "Failed to restore snapshot"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_message
            )
        
        logger.info(f"✅ Snapshot restored successfully: {request.snapshot_uid}")
        
        return RestoreSnapshotResponse(
            success=result["success"],
            message=result["message"],
            project_uid=request.project_uid,
            snapshot_uid=request.snapshot_uid,
            snapshot_name=result.get("snapshot_name"),
            trigger=request.trigger,
            chat_messages_restored=result.get("chat_messages_restored"),
            context_restored=result.get("context_restored", False),
            git_branch_merged=result.get("git_branch_merged", False),
            git_branch=result.get("git_branch"),
            static_folder_updated=result.get("static_folder_updated", False),
            restored_at=result.get("restored_at")
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
        
    except Exception as e:
        logger.error(f"❌ Unexpected error restoring snapshot: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during snapshot restoration"
        )


@router.get("/health", response_model=SnapshotHealthResponse)
async def snapshot_service_health():
    """
    Health check endpoint for snapshot service
    """
    return SnapshotHealthResponse(
        service="project_snapshots",
        status="healthy",
        version="1.0.0",
        features=[
            "create_snapshots",
            "list_snapshots",
            "delete_snapshots",
            "restore_snapshots",
            "git_backup_branches", 
            "chat_history_capture",
            "context_capture"
        ]
    )