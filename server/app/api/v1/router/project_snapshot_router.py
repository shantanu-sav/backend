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
    SnapshotHealthResponse
)
from app.services.v1.project_snapshot_service import get_snapshot_service
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/snapshots", tags=["Project Snapshots"])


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
        
        # Validate snapshot name
        if not request.snapshot_name.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Snapshot name cannot be empty"
            )
        
        if len(request.snapshot_name) > 255:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Snapshot name too long (max 255 characters)"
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
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    List all snapshots for a project with optional pagination
    
    - **project_uid**: Project unique identifier
    - **limit**: Maximum number of snapshots to return (optional, for pagination)
    - **offset**: Number of snapshots to skip (optional, for pagination)
    
    Returns a list of all snapshots created by the authenticated user for the specified project.
    Snapshots are ordered by creation date (newest first).
    
    **Features**:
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
        if not project_uid or len(project_uid.strip()) == 0:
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
        project = project_service.get_project_by_uuid_and_user_id(project_uid.strip(), user_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_uid} not found or access denied"
            )
        
        # List snapshots using service
        snapshot_service = get_snapshot_service(db)
        result = await snapshot_service.list_snapshots(
            project_id=project.id,
            project_uid=project_uid.strip(),
            user_id=user_id,
            limit=limit,
            offset=offset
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
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Delete a project snapshot - removes both Git branch and database record
    
    - **project_uid**: Project unique identifier
    - **snapshot_uid**: Unique identifier of the snapshot to delete
    
    This will:
    1. Validate project access and ownership
    2. Delete the Git backup branch (e.g., dev_backup_2)
    3. Remove the snapshot record from database
    4. Clean up any associated data
    
    **Security**: Only the project owner can delete snapshots from their project
    """
    try:
        logger.info(f"🗑️ Delete snapshot request: {snapshot_uid} from project {project_uid}")
        
        # Get user ID from token
        user_service = UserService(db)
        user_id = user_service.get_user_from_user_info(user_info).id
        logger.info(f"User ID from token: {user_id}")
        
        # Validate project_uid
        if not project_uid or len(project_uid.strip()) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Project UID cannot be empty"
            )
        
        # Validate snapshot_uid format
        if not snapshot_uid or len(snapshot_uid.strip()) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Snapshot UID cannot be empty"
            )
        
        # Validate project access and ownership
        project_service = ProjectService(db)
        project = project_service.get_project_by_uuid_and_user_id(project_uid.strip(), user_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_uid} not found or access denied"
            )
        
        # Delete snapshot using service
        snapshot_service = get_snapshot_service(db)
        result = await snapshot_service.delete_snapshot(
            snapshot_uid=snapshot_uid.strip(),
            project_uid=project_uid.strip(),
            user_id=user_id
        )
        
        if not result:
            logger.error(f"❌ Snapshot deletion failed for {snapshot_uid} in project {project_uid}")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Snapshot {snapshot_uid} not found in project {project_uid} or access denied"
            )
        
        if not result["success"]:
            logger.warning(f"⚠️ Partial deletion for snapshot {snapshot_uid}")
            # Still return success but with details about what failed
        
        logger.info(f"✅ Snapshot deleted: {snapshot_uid}")
        
        # Create response message
        if result["success"]:
            message = f"Snapshot '{result['git_branch'] or snapshot_uid}' deleted successfully"
        else:
            failed_parts = []
            if not result["git_branch_deleted"]:
                failed_parts.append("Git branch")
            if not result["database_record_deleted"]:
                failed_parts.append("database record")
            message = f"Snapshot partially deleted - failed to delete: {', '.join(failed_parts)}"
        
        return DeleteSnapshotResponse(
            success=result["success"],
            message=message,
            snapshot_uid=snapshot_uid,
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
            "git_backup_branches", 
            "chat_history_capture",
            "context_capture"
        ]
    )