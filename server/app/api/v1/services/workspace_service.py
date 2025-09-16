"""
Workspace service for CRUD operations and business logic
"""
import math
import re
import secrets
from typing import Optional, List, Tuple
from datetime import datetime, timedelta
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, or_, func
from fastapi import HTTPException
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceInvitation, WorkspaceStatus, MemberRole
from app.models.user import User
from app.api.v1.services.user_service import UserService
from app.api.v1.schemas.workspace import (
    WorkspaceCreate, 
    WorkspaceUpdate, 
    WorkspaceFilter,
    WorkspaceMemberCreate,
    WorkspaceMemberUpdate,
    WorkspaceInvitationCreate
)

import logging

class WorkspaceService:
    """Service class for workspace operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def create_workspace(self, workspace_data: WorkspaceCreate, user_info: dict) -> Workspace:
        """Create a new workspace"""
        
        user = UserService(self.db).get_user_from_user_info(user_info=user_info)
        logging.info(f"workspace user_id: {user.id}")
        # Generate slug if not provided
        slug = workspace_data.slug
        if not slug:
            slug = self._generate_slug(workspace_data.name)
        
        # Check if slug is unique
        existing_workspace = self.db.query(Workspace).filter(Workspace.slug == slug).first()
        if existing_workspace:
            raise HTTPException(status_code=400, detail="Workspace slug already exists")
        
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        
        if not user.can_create_workspace():
            raise HTTPException(status_code=403, detail="User has reached workspace limit")
        
        # Create the workspace
        db_workspace = Workspace(
            name=workspace_data.name,
            slug=slug,
            description=workspace_data.description,
            workspace_type=workspace_data.workspace_type,
            is_public=workspace_data.is_public,
            settings=workspace_data.settings,
            owner_id=user.id,
            status=WorkspaceStatus.ACTIVE
            
        )
        
        self.db.add(db_workspace)
        self.db.commit()
        self.db.refresh(db_workspace)
        
        # Add owner as member with OWNER role
        owner_member = WorkspaceMember(
            workspace_id=db_workspace.id,
            user_id=user.id,
            role=MemberRole.OWNER,
            is_active=True
        )
        self.db.add(owner_member)
        self.db.commit()
        
        return db_workspace
    
    def get_workspace(self, workspace_id: int, user_id: Optional[int] = None, username: Optional[str] = None) -> Optional[Workspace]:
        """Get a workspace by ID with access control"""
        workspace = self.db.query(Workspace).options(
            joinedload(Workspace.owner),
            joinedload(Workspace.members)
        ).filter(Workspace.id == workspace_id).first()
        
        if not workspace:
            return None

        # Resolve user_id from username if provided
        if username and user_id is None:
            user = self.db.query(User).filter(User.parent_username == username).first()
            if user:
                user_id = user.id

        # Check access - owner, member, or public workspace
        if not self._check_workspace_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        return workspace
        """Get a workspace by ID with access control"""
        workspace = self.db.query(Workspace).options(
            joinedload(Workspace.owner),
            joinedload(Workspace.members)
        ).filter(Workspace.id == workspace_id).first()
        
        if not workspace:
            return None
        
        # Check access - owner, member, or public workspace
        if not self._check_workspace_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        return workspace
    
    def get_workspaces(
        self, 
        user_id: int,
        filters: Optional[WorkspaceFilter] = None
    ) -> Tuple[List[Workspace], int]:
        """Get workspaces with filtering and pagination"""
        
        query = self.db.query(Workspace).options(
            joinedload(Workspace.owner)
        )
        
        # Base access filter - user can see workspaces they own, are members of, or are public
        query = query.outerjoin(WorkspaceMember).filter(
            or_(
                Workspace.owner_id == user_id,
                and_(
                    WorkspaceMember.user_id == user_id,
                    WorkspaceMember.is_active == True
                ),
                Workspace.is_public == True
            )
        )
        
        # Apply filters
        if filters:
            # Search filter
            if filters.search:
                search_term = f"%{filters.search}%"
                query = query.filter(
                    or_(
                        Workspace.name.ilike(search_term),
                        Workspace.description.ilike(search_term)
                    )
                )
            
            # Workspace type filter
            if filters.workspace_type:
                query = query.filter(Workspace.workspace_type == filters.workspace_type)
            
            # Status filter
            if filters.status:
                query = query.filter(Workspace.status == filters.status)
            
            # Owner filter
            if filters.owner_id:
                query = query.filter(Workspace.owner_id == filters.owner_id)
            
            # Public filter
            if filters.is_public is not None:
                query = query.filter(Workspace.is_public == filters.is_public)
        
        # Remove duplicates from join
        query = query.distinct()
        
        # Get total count
        total = query.count()
        
        # Apply pagination
        if filters:
            offset = (filters.page - 1) * filters.size
            query = query.offset(offset).limit(filters.size)
        
        # Order by updated_at desc
        query = query.order_by(Workspace.updated_at.desc())
        
        workspaces = query.all()
        return workspaces, total
    
    def update_workspace(self, workspace_id: int, workspace_data: WorkspaceUpdate, user_id: Optional[int] = None, username: Optional[str] = None) -> Optional[Workspace]:
        """Update a workspace"""
        # Resolve user_id from username if provided
        if username and user_id is None:
            user = self.db.query(User).filter(User.parent_username == username).first()
            if user:
                user_id = user.id

        workspace = self.get_workspace(workspace_id, user.id)
        if not workspace:
            return None
        
        # Check if user can edit (owner or admin)
        if not self._check_workspace_edit_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Check if user can edit (owner or admin)
        if not self._check_workspace_edit_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Update fields
        update_data = workspace_data.dict(exclude_unset=True)
        for field, value in update_data.items():
            setattr(workspace, field, value)
        
        self.db.commit()
        self.db.refresh(workspace)
        
        return workspace
    
    def delete_workspace(self, workspace_id: int, user_id: int) -> bool:
        """Delete a workspace"""
        workspace = self.get_workspace(workspace_id, user_id)
        if not workspace:
            return False
        
        # Only owner can delete workspace
        if workspace.owner_id != user_id:
            raise HTTPException(status_code=403, detail="Only owner can delete workspace")
        
        self.db.delete(workspace)
        self.db.commit()
        
        return True
    
    # Member management methods
    def add_member(self, workspace_id: int, member_data: WorkspaceMemberCreate, user_id: int) -> WorkspaceMember:
        """Add a member to workspace"""
        workspace = self.get_workspace(workspace_id, user_id)
        if not workspace:
            raise HTTPException(status_code=404, detail="Workspace not found")
        
        # Check if user can add members (owner or admin)
        if not self._check_workspace_admin_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Check if user to be added exists
        new_user = self.db.query(User).filter(User.id == member_data.user_id).first()
        if not new_user:
            raise HTTPException(status_code=404, detail="User not found")
        
        # Check if user is already a member
        existing_member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == member_data.user_id
            )
        ).first()
        
        if existing_member:
            if existing_member.is_active:
                raise HTTPException(status_code=400, detail="User is already a member")
            else:
                # Reactivate existing member
                existing_member.is_active = True
                existing_member.role = member_data.role
                self.db.commit()
                return existing_member
        
        # Create new member
        db_member = WorkspaceMember(
            workspace_id=workspace_id,
            user_id=member_data.user_id,
            role=member_data.role,
            is_active=True
        )
        
        self.db.add(db_member)
        self.db.commit()
        self.db.refresh(db_member)
        
        return db_member
    
    def update_member(self, workspace_id: int, member_id: int, member_data: WorkspaceMemberUpdate, user_id: int) -> Optional[WorkspaceMember]:
        """Update a workspace member"""
        workspace = self.get_workspace(workspace_id, user_id)
        if not workspace:
            return None
        
        # Check if user can update members (owner or admin)
        if not self._check_workspace_admin_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.id == member_id,
                WorkspaceMember.workspace_id == workspace_id
            )
        ).first()
        
        if not member:
            return None
        
        # Update fields
        update_data = member_data.dict(exclude_unset=True)
        for field, value in update_data.items():
            setattr(member, field, value)
        
        self.db.commit()
        self.db.refresh(member)
        
        return member
    
    def remove_member(self, workspace_id: int, member_id: int, user_id: int) -> bool:
        """Remove a member from workspace"""
        workspace = self.get_workspace(workspace_id, user_id)
        if not workspace:
            return False
        
        # Check if user can remove members (owner or admin)
        if not self._check_workspace_admin_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.id == member_id,
                WorkspaceMember.workspace_id == workspace_id
            )
        ).first()
        
        if not member:
            return False
        
        # Cannot remove workspace owner
        if member.role == MemberRole.OWNER:
            raise HTTPException(status_code=400, detail="Cannot remove workspace owner")
        
        self.db.delete(member)
        self.db.commit()
        
        return True
    
    def get_workspace_members(self, workspace_id: int, user_id: int) -> List[WorkspaceMember]:
        """Get all members of a workspace"""
        workspace = self.get_workspace(workspace_id, user_id)
        if not workspace:
            raise HTTPException(status_code=404, detail="Workspace not found")
        
        return self.db.query(WorkspaceMember).options(
            joinedload(WorkspaceMember.user)
        ).filter(
            and_(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.is_active == True
            )
        ).all()
    
    # Invitation methods
    def create_invitation(self, workspace_id: int, invitation_data: WorkspaceInvitationCreate, user_id: int) -> WorkspaceInvitation:
        """Create a workspace invitation"""
        workspace = self.get_workspace(workspace_id, user_id)
        if not workspace:
            raise HTTPException(status_code=404, detail="Workspace not found")
        
        # Check if user can invite (owner or admin)
        if not self._check_workspace_admin_access(workspace, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Check if user is already invited or a member
        existing_invitation = self.db.query(WorkspaceInvitation).filter(
            and_(
                WorkspaceInvitation.workspace_id == workspace_id,
                WorkspaceInvitation.email == invitation_data.email,
                WorkspaceInvitation.is_accepted == False,
                WorkspaceInvitation.is_expired == False
            )
        ).first()
        
        if existing_invitation:
            raise HTTPException(status_code=400, detail="User already has a pending invitation")
        
        # Generate invitation token
        token = secrets.token_urlsafe(32)
        
        # Create invitation
        db_invitation = WorkspaceInvitation(
            workspace_id=workspace_id,
            email=invitation_data.email,
            role=invitation_data.role,
            invited_by_id=user_id,
            token=token,
            expires_at=datetime.utcnow() + timedelta(days=7)  # Expires in 7 days
        )
        
        self.db.add(db_invitation)
        self.db.commit()
        self.db.refresh(db_invitation)
        
        return db_invitation
    
    def accept_invitation(self, token: str, user_id: int) -> WorkspaceMember:
        """Accept a workspace invitation"""
        invitation = self.db.query(WorkspaceInvitation).filter(
            WorkspaceInvitation.token == token
        ).first()
        
        if not invitation:
            raise HTTPException(status_code=404, detail="Invitation not found")
        
        if invitation.is_accepted:
            raise HTTPException(status_code=400, detail="Invitation already accepted")
        
        if invitation.is_expired or invitation.expires_at < datetime.utcnow():
            raise HTTPException(status_code=400, detail="Invitation expired")
        
        # Get user email to verify
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user or user.email != invitation.email:
            raise HTTPException(status_code=400, detail="Email mismatch")
        
        # Check if user is already a member
        existing_member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.workspace_id == invitation.workspace_id,
                WorkspaceMember.user_id == user_id
            )
        ).first()
        
        if existing_member and existing_member.is_active:
            raise HTTPException(status_code=400, detail="User is already a member")
        
        # Create or reactivate member
        if existing_member:
            existing_member.is_active = True
            existing_member.role = invitation.role
            member = existing_member
        else:
            member = WorkspaceMember(
                workspace_id=invitation.workspace_id,
                user_id=user_id,
                role=invitation.role,
                is_active=True
            )
            self.db.add(member)
        
        # Mark invitation as accepted
        invitation.is_accepted = True
        invitation.accepted_at = datetime.utcnow()
        
        self.db.commit()
        self.db.refresh(member)
        
        return member
    
    def _generate_slug(self, name: str) -> str:
        """Generate a unique slug for the workspace"""
        # Create base slug from name
        base_slug = re.sub(r'[^a-zA-Z0-9-]', '-', name.lower())
        base_slug = re.sub(r'-+', '-', base_slug).strip('-')
        
        # Ensure slug is unique
        slug = base_slug
        counter = 1
        
        while self.db.query(Workspace).filter(Workspace.slug == slug).first():
            slug = f"{base_slug}-{counter}"
            counter += 1
        
        return slug
    
    def _check_workspace_access(self, workspace: Workspace, user_id: int) -> bool:
        """Check if user has access to workspace"""
        # Public workspace
        if workspace.is_public:
            return True
        
        # Owner has access
        if workspace.owner_id == user_id:
            return True
        
        # Check if user is member
        member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.workspace_id == workspace.id,
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.is_active == True
            )
        ).first()
        
        return member is not None
    
    def _check_workspace_edit_access(self, workspace: Workspace, user_id: int) -> bool:
        """Check if user can edit workspace"""
        # Owner can edit
        if workspace.owner_id == user_id:
            return True
        
        # Admin members can edit
        member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.workspace_id == workspace.id,
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.is_active == True,
                WorkspaceMember.role.in_([MemberRole.OWNER, MemberRole.ADMIN])
            )
        ).first()
        
        return member is not None
    
    def _check_workspace_admin_access(self, workspace: Workspace, user_id: int) -> bool:
        """Check if user has admin access to workspace"""
        # Owner has admin access
        if workspace.owner_id == user_id:
            return True
        
        # Admin members have admin access
        member = self.db.query(WorkspaceMember).filter(
            and_(
                WorkspaceMember.workspace_id == workspace.id,
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.is_active == True,
                WorkspaceMember.role.in_([MemberRole.OWNER, MemberRole.ADMIN])
            )
        ).first()
        
        return member is not None
    
    def get_workspace_stats(self, user_id: int) -> dict:
        """Get workspace statistics for user"""
        owned_workspaces = self.db.query(func.count(Workspace.id)).filter(
            Workspace.owner_id == user_id
        ).scalar()
        
        member_workspaces = self.db.query(func.count(WorkspaceMember.id)).filter(
            and_(
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.is_active == True,
                WorkspaceMember.role != MemberRole.OWNER
            )
        ).scalar()
        
        return {
            "owned_workspaces": owned_workspaces,
            "member_workspaces": member_workspaces,
            "total_workspaces": owned_workspaces + member_workspaces
        }
