"""
Pydantic schemas for Supabase data API responses
"""
from pydantic import BaseModel, Field
from typing import Dict, Optional
from datetime import datetime


class SupabaseProjectBranchInfo(BaseModel):
    """Information for a single Supabase project branch"""
    project_id: Optional[str] = Field(None, description="Supabase project ID for this branch")
    api_key: Optional[str] = Field(None, description="Decrypted API key for this branch")


class SupabaseProjectDataResponse(BaseModel):
    """Response containing Supabase project information for all branches"""
    project_uid: Optional[str] = Field(None, description="Backend project UID this Supabase project is allocated to")
    main: SupabaseProjectBranchInfo = Field(..., description="Information for the main branch")
    development: SupabaseProjectBranchInfo = Field(..., description="Information for the development branch")

    class Config:
        from_attributes = True


class SupabaseProjectNotFoundResponse(BaseModel):
    """Response when no Supabase project is found for the given backend project UID"""
    error: str = Field(..., description="Error message")
    project_uid: str = Field(..., description="Backend project UID that was queried")
    message: str = Field(
        default="No Supabase project has been allocated to this backend project",
        description="Detailed message"
    )


class SupabaseAuthRequest(BaseModel):
    """Request body for Supabase authentication"""
    project_uid: str = Field(..., description="Backend project UID")
    branch: str = Field(..., description="Branch name (main or development)")


class SupabaseAuthResponse(BaseModel):
    """Response containing Supabase JWT access token"""
    access_token: str
