"""
Project Snapshot Schemas - Request and Response models
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from enum import Enum

from app.models.snapshot import SnapshotTrigger, SnapshotStatus


class CreateSnapshotRequest(BaseModel):
    """Request model for creating snapshots"""
    project_uid: str = Field(..., description="Project unique identifier")
    snapshot_name: str = Field(..., min_length=3, max_length=255, description="Human-readable name for the snapshot")
    trigger: SnapshotTrigger = Field(
        default=SnapshotTrigger.USER_ACTION,
        description="What triggered this snapshot (USER_ACTION, SYSTEM_AUTO, DEPLOYMENT)"
    )

    class Config:
        json_encoders = {
            SnapshotTrigger: lambda v: v.value
        }


class CreateSnapshotResponse(BaseModel):
    """Response model for snapshot creation"""
    success: bool = Field(..., description="Whether the snapshot was created successfully")
    message: str = Field(..., description="Human-readable result message")
    snapshot_uid: Optional[str] = Field(None, description="Unique identifier for the created snapshot")
    snapshot_id: Optional[int] = Field(None, description="Database ID of the created snapshot")
    git_branch: Optional[str] = Field(None, description="Git backup branch name (e.g., dev_backup_1)")
    chat_messages_count: Optional[int] = Field(None, description="Number of chat messages captured")
    thumbnail_base64: Optional[str] = Field(None, description="Base64 encoded thumbnail image from project")
    created_at: Optional[str] = Field(None, description="ISO timestamp when snapshot was created")

    class Config:
        schema_extra = {
            "example": {
                "success": True,
                "message": "Snapshot 'Before major refactor' created successfully",
                "snapshot_uid": "a1b2c3d4",
                "snapshot_id": 123,
                "git_branch": "dev_backup_3",
                "chat_messages_count": 25,
                "thumbnail_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB...",
                "created_at": "2025-10-03T10:30:00.000Z"
            }
        }


class DeleteSnapshotResponse(BaseModel):
    """Response model for snapshot deletion"""
    success: bool = Field(..., description="Whether the snapshot was deleted successfully")
    message: str = Field(..., description="Human-readable result message")
    snapshot_uid: str = Field(..., description="Unique identifier of the deleted snapshot")
    trigger: SnapshotTrigger = Field(default=SnapshotTrigger.USER_ACTION, description="What triggered this deletion")
    git_branch_deleted: bool = Field(..., description="Whether the Git branch was deleted")
    database_record_deleted: bool = Field(..., description="Whether the database record was deleted")

    class Config:
        json_encoders = {
            SnapshotTrigger: lambda v: v.value
        }
        schema_extra = {
            "example": {
                "success": True,
                "message": "Snapshot 'dev_backup_2' deleted successfully",
                "snapshot_uid": "a1b2c3d4",
                "trigger": "user_action",
                "git_branch_deleted": True,
                "database_record_deleted": True
            }
        }


class SnapshotInfo(BaseModel):
    """Individual snapshot information for list responses"""
    snapshot_uid: str = Field(..., description="Unique identifier for the snapshot")
    snapshot_id: int = Field(..., description="Database ID of the snapshot")
    snapshot_name: str = Field(..., description="Human-readable name for the snapshot")
    status: SnapshotStatus = Field(..., description="Current status of the snapshot")
    trigger: SnapshotTrigger = Field(..., description="What triggered this snapshot")
    git_branch: Optional[str] = Field(None, description="Git backup branch name")
    git_commit_hash: Optional[str] = Field(None, description="Git commit hash at snapshot time")
    chat_messages_count: Optional[int] = Field(None, description="Number of chat messages captured")
    is_restorable: bool = Field(..., description="Whether this snapshot can be restored")
    restore_count: int = Field(..., description="Number of times this snapshot has been restored")
    thumbnail_base64: Optional[str] = Field(None, description="Base64 encoded thumbnail image from project")
    created_at: Optional[str] = Field(None, description="ISO timestamp when snapshot was created")
    created_by_id: int = Field(..., description="ID of user who created the snapshot")

    class Config:
        json_encoders = {
            SnapshotStatus: lambda v: v.value,
            SnapshotTrigger: lambda v: v.value
        }
        schema_extra = {
            "example": {
                "snapshot_uid": "a1b2c3d4",
                "snapshot_id": 123,
                "snapshot_name": "Before major refactor",
                "status": "completed",
                "trigger": "user_action",
                "git_branch": "dev_backup_3",
                "git_commit_hash": "abc123def456",
                "chat_messages_count": 25,
                "is_restorable": True,
                "restore_count": 0,
                "thumbnail_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB...",
                "created_at": "2025-10-03T10:30:00.000Z",
                "created_by_id": 456
            }
        }


class ListSnapshotsResponse(BaseModel):
    """Response model for listing project snapshots"""
    success: bool = Field(..., description="Whether the request was successful")
    message: str = Field(..., description="Human-readable result message")
    project_uid: str = Field(..., description="Project unique identifier")
    total_count: int = Field(..., description="Total number of snapshots for this project")
    snapshots: List[SnapshotInfo] = Field(..., description="List of snapshot details")

    class Config:
        schema_extra = {
            "example": {
                "success": True,
                "message": "Found 3 snapshots for project abc123",
                "project_uid": "abc123",
                "total_count": 3,
                "snapshots": [
                    {
                        "snapshot_uid": "a1b2c3d4",
                        "snapshot_id": 123,
                        "snapshot_name": "Before major refactor",
                        "status": "completed",
                        "trigger": "user_action",
                        "git_branch": "dev_backup_3",
                        "git_commit_hash": "abc123def456",
                        "chat_messages_count": 25,
                        "is_restorable": True,
                        "restore_count": 0,
                        "thumbnail_base64": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB...",
                        "created_at": "2025-10-03T10:30:00.000Z",
                        "created_by_id": 456
                    }
                ]
            }
        }


class RestoreSnapshotRequest(BaseModel):
    """Request model for restoring snapshots"""
    project_uid: str = Field(..., description="Project unique identifier")
    snapshot_uid: str = Field(..., description="Snapshot unique identifier to restore")
    trigger: SnapshotTrigger = Field(
        default=SnapshotTrigger.USER_ACTION,
        description="What triggered this restore operation (USER_ACTION, SYSTEM_AUTO, DEPLOYMENT)"
    )

    class Config:
        json_encoders = {
            SnapshotTrigger: lambda v: v.value
        }
        schema_extra = {
            "example": {
                "project_uid": "abc123",
                "snapshot_uid": "a1b2c3d4",
                "trigger": "user_action"
            }
        }


class RestoreSnapshotResponse(BaseModel):
    """Response model for snapshot restoration"""
    success: bool = Field(..., description="Whether the snapshot was restored successfully")
    message: str = Field(..., description="Human-readable result message")
    project_uid: str = Field(..., description="Project unique identifier")
    snapshot_uid: str = Field(..., description="Snapshot unique identifier that was restored")
    snapshot_name: Optional[str] = Field(None, description="Name of the restored snapshot")
    trigger: Optional[SnapshotTrigger] = Field(None, description="What triggered this restore operation")
    chat_messages_restored: Optional[int] = Field(None, description="Number of chat messages restored")
    context_restored: bool = Field(False, description="Whether context was restored")
    git_branch_merged: bool = Field(False, description="Whether backup Git branch was merged to development")
    git_branch: Optional[str] = Field(None, description="Git backup branch name that was merged")
    static_folder_updated: bool = Field(False, description="Whether static folder was updated with restored code")
    restored_at: Optional[str] = Field(None, description="ISO timestamp when restoration completed")

    class Config:
        schema_extra = {
            "example": {
                "success": True,
                "message": "Snapshot 'Before major refactor' restored successfully",
                "project_uid": "abc123",
                "snapshot_uid": "a1b2c3d4",
                "snapshot_name": "Before major refactor",
                "trigger": "user_action",
                "chat_messages_restored": 25,
                "context_restored": True,
                "git_branch_merged": True,
                "git_branch": "dev_backup_3",
                "static_folder_updated": True,
                "restored_at": "2025-10-07T10:30:00.000Z"
            }
        }


class SnapshotHealthResponse(BaseModel):
    """Response model for snapshot service health check"""
    service: str = Field(..., description="Service name")
    status: str = Field(..., description="Service status")
    version: str = Field(..., description="Service version")
    features: list[str] = Field(..., description="Available features")

    class Config:
        schema_extra = {
            "example": {
                "service": "project_snapshots",
                "status": "healthy",
                "version": "1.0.0",
                "features": [
                    "create_snapshots",
                    "delete_snapshots",
                    "list_snapshots",
                    "restore_snapshots",
                    "git_backup_branches",
                    "chat_history_capture",
                    "context_capture"
                ]
            }
        }