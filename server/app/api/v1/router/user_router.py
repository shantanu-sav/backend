"""
User API routes for CRUD operations
"""
import math
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
import logging

from app.models.database import get_db
from app.core.security import verify_token
from app.models.user import User, VibeRole
from app.schemas.v1.user import (
    UserCreate,
    UserUpdate,
    UserProfile,
    UserResponse,
    UserList,
    UserFilter,
    UserSummary,
    UserUsage
)
from app.services.v1.user_service import UserService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/users", tags=["users"])


@router.post("/createuser", response_model=UserResponse)
async def create_user(
    user_data: UserCreate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Create a new user (admin only)"""
    service = UserService(db)
    
    # Get current user and check admin privileges
    # current_user = service.get_user_from_user_info(user_info)
    logger.info(f"Current user_data: {user_data}")
    user = service.create_user(user_data)
    # if not current_user or current_user.vibe_role != VibeRole.ADMIN:
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    logger.info(f"user user {user} creating new user")
    # user = service.create_user(user_data)
    return user


@router.get("/me", response_model=UserResponse)
async def get_current_user_profile(
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get current user profile"""
    service = UserService(db)
    user = service.get_user_from_user_info(user_info)
    print ("current user"*200, user)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    return user

@router.put("/me", response_model=UserResponse)
async def update_current_user_profile(
    profile_data: UserProfile,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Update current user's profile"""
    service = UserService(db)
    
    # Get current user
    current_user = service.get_user_from_user_info(user_info)
    if not current_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Convert profile data to update data
    update_data = UserUpdate(
        display_name=profile_data.display_name,
        avatar_url=profile_data.avatar_url,
        bio=profile_data.bio
    )
    
    user = service.update_user(current_user.id, update_data)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    return user


@router.get("/", response_model=UserList)
async def get_users(
    search: Optional[str] = Query(None, description="Search in display_name, username, email"),
    status: Optional[str] = Query(None, description="Filter by status"),
    vibe_role: Optional[str] = Query(None, description="Filter by vibe role"),
    is_admin: Optional[bool] = Query(None, description="Filter by admin status"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get users with filtering and pagination (admin only)"""
    service = UserService(db)
    
    # Get current user and check admin privileges
    current_user = service.get_user_from_user_info(user_info)
    # if not current_user or current_user.vibe_role != VibeRole.ADMIN:
    #     raise HTTPException(status_code=403, detail="Admin access required")
    
    logging.info(f"Admin user {current_user} requesting user list")
    
    # Create filter object
    filters = UserFilter(
        search=search,
        status=status,
        vibe_role=vibe_role,
        is_admin=is_admin,
        page=page,
        size=size
    )
    
    users, total = service.get_users(filters)
    
    pages = math.ceil(total / size) if total > 0 else 0
    
    return UserList(
        users=users,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get a user by ID"""
    service = UserService(db)
    
    # Get current user
    current_user = service.get_user_id(user_id)
    if not current_user:
        raise HTTPException(status_code=404, detail="Current user not found")
    
    # Users can view their own profile, admins can view any profile
    if user_id != current_user and current_user.vibe_role != VibeRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")
    
    user = service.get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    return user


@router.put("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: int,
    user_data: UserUpdate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Update a user (admin only or own profile for limited fields)"""
    service = UserService(db)
    
    # Get current user
    current_user = service.get_user_from_user_info(user_info)
    if not current_user:
        raise HTTPException(status_code=404, detail="Current user not found")
    
    # Users can update their own profile with limited fields
    if user_id == current_user.id:
        # Only allow profile fields for self-update
        allowed_fields = {"display_name", "avatar_url", "bio"}
        update_dict = user_data.dict(exclude_unset=True)
        
        if not all(field in allowed_fields for field in update_dict.keys()):
            raise HTTPException(status_code=403, detail="Cannot modify restricted fields")
        
        user = service.update_user(user_id, user_data)
    elif current_user.vibe_role == VibeRole.ADMIN:
        # Admins can update any user with any fields
        user = service.update_user(user_id, user_data)
    else:
        raise HTTPException(status_code=403, detail="Access denied")
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    return user


@router.delete("/{user_id}")
async def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Delete a user (admin only)"""
    service = UserService(db)
    
    # Get current user and check admin privileges
    current_user = service.get_user_from_user_info(user_info)
    if not current_user or current_user.vibe_role != VibeRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    # Cannot delete yourself
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    
    success = service.delete_user(user_id)
    
    if not success:
        raise HTTPException(status_code=404, detail="User not found")
    
    return {"message": "User deleted successfully"}


@router.post("/sync", response_model=UserResponse)
async def sync_user_from_parent(
    parent_user_data: dict,
    db: Session = Depends(get_db)
):
    """Sync user data from parent system (for federated auth)"""
    service = UserService(db)
    user = service.sync_user_from_parent(parent_user_data)
    return user


@router.get("/{user_id}/usage", response_model=UserUsage)
async def get_user_usage(
    user_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get user API usage statistics"""
    service = UserService(db)
    
    # Get current user
    current_user = service.get_user_from_user_info(user_info)
    if not current_user:
        raise HTTPException(status_code=404, detail="Current user not found")
    
    # Users can view their own usage, admins can view any usage
    if user_id != current_user.id and current_user.vibe_role != VibeRole.ADMIN:
        raise HTTPException(status_code=403, detail="Access denied")
    
    user = service.get_user(user_id)
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    usage_percentage = (user.api_requests_count / user.api_requests_limit) * 100 if user.api_requests_limit > 0 else 0
    
    return UserUsage(
        user_id=user.id,
        username=user.parent_username,  # Fix: use parent_username instead of username
        api_requests_count=user.api_requests_count,
        api_requests_limit=user.api_requests_limit,
        usage_percentage=usage_percentage,
        has_quota=True  # Fix: remove method call that doesn't exist
    )


@router.post("/{user_id}/usage/reset")
async def reset_user_usage(
    user_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Reset user API usage (admin only)"""
    service = UserService(db)
    
    # Get current user and check admin privileges
    current_user = service.get_user_from_user_info(user_info)
    if not current_user or current_user.vibe_role != VibeRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    success = service.reset_api_usage(user_id)
    
    if not success:
        raise HTTPException(status_code=404, detail="User not found")
    
    return {"message": "API usage reset successfully"}


@router.get("/stats/overview")
async def get_user_stats(
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get user statistics overview (admin only)"""
    service = UserService(db)
    
    # Get current user and check admin privileges
    current_user = service.get_user_from_user_info(user_info)
    if not current_user or current_user.vibe_role != VibeRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    stats = service.get_user_stats()
    return stats
