"""
Workspace API routes for CRUD operations
"""
import math
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.models.database import get_db
from app.core.security import verify_token
from app.models.user import User
from app.api.v1.schemas.workspace import (
    WorkspaceCreate,
    WorkspaceUpdate,
    WorkspaceResponse,
    WorkspaceList,
    WorkspaceFilter,
    WorkspaceMemberCreate,
    WorkspaceMemberUpdate,
    WorkspaceMemberResponse,
    WorkspaceMemberList,
    WorkspaceInvitationCreate,
    WorkspaceInvitationResponse,
    WorkspaceInvitationList,
    WorkspaceInvitationFilter
)
from app.api.v1.services.workspace_service import WorkspaceService

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.post("/", response_model=WorkspaceResponse)
async def create_workspace(
    workspace_data: WorkspaceCreate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Create a new workspace"""
    service = WorkspaceService(db)
    #we need to get the user from current_user , it may not have id passed in jwt
    workspace = service.create_workspace(workspace_data, user_info=user_info)
    return workspace


@router.get("/", response_model=WorkspaceList)
async def get_workspaces(
    workspace_type: Optional[str] = Query(None, description="Filter by workspace type"),
    status: Optional[str] = Query(None, description="Filter by status"),
    search: Optional[str] = Query(None, description="Search in name and description"),
    owner_only: bool = Query(False, description="Show only workspaces owned by current user"),
    member_only: bool = Query(False, description="Show only workspaces where user is a member"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get workspaces with filtering and pagination"""
    service = WorkspaceService(db)
    
    # Create filter object
    filters = WorkspaceFilter(
        workspace_type=workspace_type,
        status=status,
        search=search,
        owner_id=999 if owner_only else None,
        member_user_id=999 if member_only else None,
        page=page,
        size=size
    )
    
    workspaces, total = service.get_workspaces(filters, 999)
    
    pages = math.ceil(total / size) if total > 0 else 0
    
    return WorkspaceList(
        workspaces=workspaces,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
async def get_workspace(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get a workspace by ID"""
    service = WorkspaceService(db)
    workspace = service.get_workspace(workspace_id, username=current_user["username"])

    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    return workspace


@router.put("/{workspace_id}", response_model=WorkspaceResponse)
async def update_workspace(
    workspace_id: int,
    workspace_data: WorkspaceUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Update a workspace"""
    service = WorkspaceService(db)
    
    # Check if user has permission to update
    if not service.can_user_manage_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    workspace = service.update_workspace(workspace_id, workspace_data, 999)
    
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    return workspace


@router.delete("/{workspace_id}")
async def delete_workspace(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Delete a workspace"""
    service = WorkspaceService(db)
    
    # Check if user has permission to delete (owner only)
    if not service.is_workspace_owner(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Only workspace owner can delete workspace")
    
    success = service.delete_workspace(workspace_id, 999)
    
    if not success:
        raise HTTPException(status_code=404, detail="Workspace not found")
    
    return {"message": "Workspace deleted successfully"}


# Member Management Routes


@router.get("/{workspace_id}/members", response_model=WorkspaceMemberList)
async def get_workspace_members(
    workspace_id: int,
    role: Optional[str] = Query(None, description="Filter by member role"),
    search: Optional[str] = Query(None, description="Search in member names"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get workspace members with filtering and pagination"""
    service = WorkspaceService(db)
    
    # Check if user has access to workspace
    if not service.can_user_access_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    members, total = service.get_workspace_members(workspace_id, role, search, page, size)
    
    pages = math.ceil(total / size) if total > 0 else 0
    
    return WorkspaceMemberList(
        members=members,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.post("/{workspace_id}/members", response_model=WorkspaceMemberResponse)
async def add_workspace_member(
    workspace_id: int,
    member_data: WorkspaceMemberCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Add a member to workspace"""
    service = WorkspaceService(db)
    
    # Check if user can manage workspace
    if not service.can_user_manage_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    member = service.add_workspace_member(workspace_id, member_data, 999)
    
    if not member:
        raise HTTPException(status_code=400, detail="Failed to add member")
    
    return member


@router.put("/{workspace_id}/members/{member_id}", response_model=WorkspaceMemberResponse)
async def update_workspace_member(
    workspace_id: int,
    member_id: int,
    member_data: WorkspaceMemberUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Update a workspace member"""
    service = WorkspaceService(db)
    
    # Check if user can manage workspace
    if not service.can_user_manage_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    member = service.update_workspace_member(member_id, member_data, 999)
    
    if not member or member.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Member not found")
    
    return member


@router.delete("/{workspace_id}/members/{member_id}")
async def remove_workspace_member(
    workspace_id: int,
    member_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Remove a member from workspace"""
    service = WorkspaceService(db)
    
    # Check if user can manage workspace or is removing themselves
    member = service.get_workspace_member(member_id)
    if not member or member.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Member not found")
    
    can_manage = service.can_user_manage_workspace(workspace_id, 999)
    is_self_removal = member.user_id == 999
    
    if not (can_manage or is_self_removal):
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Prevent owner from removing themselves
    if is_self_removal and service.is_workspace_owner(workspace_id, 999):
        raise HTTPException(status_code=400, detail="Workspace owner cannot leave workspace")
    
    success = service.remove_workspace_member(member_id, 999)
    
    if not success:
        raise HTTPException(status_code=404, detail="Member not found")
    
    return {"message": "Member removed successfully"}


# Invitation Management Routes


@router.get("/{workspace_id}/invitations", response_model=WorkspaceInvitationList)
async def get_workspace_invitations(
    workspace_id: int,
    status: Optional[str] = Query(None, description="Filter by invitation status"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get workspace invitations with filtering and pagination"""
    service = WorkspaceService(db)
    
    # Check if user can manage workspace
    if not service.can_user_manage_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    filters = WorkspaceInvitationFilter(
        workspace_id=workspace_id,
        status=status,
        page=page,
        size=size
    )
    
    invitations, total = service.get_workspace_invitations(filters)
    
    pages = math.ceil(total / size) if total > 0 else 0
    
    return WorkspaceInvitationList(
        invitations=invitations,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.post("/{workspace_id}/invitations", response_model=WorkspaceInvitationResponse)
async def create_workspace_invitation(
    workspace_id: int,
    invitation_data: WorkspaceInvitationCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Create a workspace invitation"""
    service = WorkspaceService(db)
    
    # Check if user can manage workspace
    if not service.can_user_manage_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    invitation = service.create_workspace_invitation(workspace_id, invitation_data, 999)
    
    if not invitation:
        raise HTTPException(status_code=400, detail="Failed to create invitation")
    
    return invitation


@router.get("/invitations/me", response_model=WorkspaceInvitationList)
async def get_my_invitations(
    status: Optional[str] = Query(None, description="Filter by invitation status"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get invitations for current user"""
    service = WorkspaceService(db)
    
    filters = WorkspaceInvitationFilter(
        invited_user_id=999,
        status=status,
        page=page,
        size=size
    )
    
    invitations, total = service.get_workspace_invitations(filters)
    
    pages = math.ceil(total / size) if total > 0 else 0
    
    return WorkspaceInvitationList(
        invitations=invitations,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.post("/invitations/{invitation_id}/accept", response_model=WorkspaceMemberResponse)
async def accept_workspace_invitation(
    invitation_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Accept a workspace invitation"""
    service = WorkspaceService(db)
    
    member = service.accept_workspace_invitation(invitation_id, 999)
    
    if not member:
        raise HTTPException(status_code=400, detail="Invalid invitation or already processed")
    
    return member


@router.post("/invitations/{invitation_id}/decline")
async def decline_workspace_invitation(
    invitation_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Decline a workspace invitation"""
    service = WorkspaceService(db)
    
    success = service.decline_workspace_invitation(invitation_id, 999)
    
    if not success:
        raise HTTPException(status_code=400, detail="Invalid invitation or already processed")
    
    return {"message": "Invitation declined"}


@router.delete("/{workspace_id}/invitations/{invitation_id}")
async def cancel_workspace_invitation(
    workspace_id: int,
    invitation_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Cancel a workspace invitation"""
    service = WorkspaceService(db)
    
    # Check if user can manage workspace
    if not service.can_user_manage_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    success = service.cancel_workspace_invitation(invitation_id, 999)
    
    if not success:
        raise HTTPException(status_code=404, detail="Invitation not found")
    
    return {"message": "Invitation cancelled"}


# Statistics and Overview Routes


@router.get("/{workspace_id}/stats")
async def get_workspace_stats(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get workspace statistics"""
    service = WorkspaceService(db)
    
    # Check if user has access to workspace
    if not service.can_user_access_workspace(workspace_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    stats = service.get_workspace_stats(workspace_id)
    return stats


@router.get("/stats/overview")
async def get_workspace_overview(
    db: Session = Depends(get_db),
    current_user: dict = Depends(verify_token)
):
    """Get workspace overview for current user"""
    service = WorkspaceService(db)
    overview = service.get_user_workspace_overview(999)
    return overview
