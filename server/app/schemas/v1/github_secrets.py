from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime


class CreateSecretRequest(BaseModel):
    """Request model for creating a new secret"""
    project_uid: str = Field(..., description="Project unique identifier")
    secret_name: str = Field(..., description="Name of the secret (e.g., DATABASE_URL)")
    secret_value: str = Field(..., description="Value of the secret")


class UpdateSecretRequest(BaseModel):
    """Request model for updating an existing secret"""
    project_uid: str = Field(..., description="Project unique identifier")
    secret_name: str = Field(..., description="Name of the secret to update")
    secret_value: str = Field(..., description="New value of the secret")


class DeleteSecretRequest(BaseModel):
    """Request model for deleting a secret"""
    project_uid: str = Field(..., description="Project unique identifier")
    secret_name: str = Field(..., description="Name of the secret to delete")


class SecretInfo(BaseModel):
    """Model for individual secret information"""
    name: str = Field(..., description="Name of the secret")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class ListSecretsResponse(BaseModel):
    """Response model for listing secrets"""
    success: bool = Field(..., description="Whether the operation was successful")
    secrets: List[SecretInfo] = Field(default=[], description="List of secrets")
    total_count: int = Field(..., description="Total number of secrets")
    error: Optional[str] = Field(None, description="Error message if failed")


class SecretOperationResponse(BaseModel):
    """Generic response model for secret operations"""
    success: bool = Field(..., description="Whether the operation was successful")
    message: Optional[str] = Field(None, description="Success message")
    secret_name: Optional[str] = Field(None, description="Name of the secret")
    action: Optional[str] = Field(None, description="Action performed (created/updated)")
    error: Optional[str] = Field(None, description="Error message if failed")
