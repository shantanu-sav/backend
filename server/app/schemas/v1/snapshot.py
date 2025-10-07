"""
Project Snapshot Schemas - Request and Response models
"""
from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum

from app.models.snapshot import SnapshotTrigger


class CreateSnapshotRequest(BaseModel):
    """Request model for creating snapshots"""
    project_uid: str = Field(..., description="Project unique identifier")
    snapshot_name: str = Field(..., min_length=3, max_length=255, description="Human-readable name for the snapshot")
    trigger: Optional[SnapshotTrigger] = Field(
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
                "created_at": "2025-10-03T10:30:00.000Z"
            }
        }


class DeleteSnapshotResponse(BaseModel):
    """Response model for snapshot deletion"""
    success: bool = Field(..., description="Whether the snapshot was deleted successfully")
    message: str = Field(..., description="Human-readable result message")
    snapshot_uid: str = Field(..., description="Unique identifier of the deleted snapshot")
    git_branch_deleted: bool = Field(..., description="Whether the Git branch was deleted")
    database_record_deleted: bool = Field(..., description="Whether the database record was deleted")

    class Config:
        schema_extra = {
            "example": {
                "success": True,
                "message": "Snapshot 'dev_backup_2' deleted successfully",
                "snapshot_uid": "a1b2c3d4",
                "git_branch_deleted": True,
                "database_record_deleted": True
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
                    "git_backup_branches",
                    "chat_history_capture",
                    "context_capture"
                ]
            }
        }