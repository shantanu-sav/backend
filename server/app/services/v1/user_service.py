"""
User service for CRUD operations and business logic
"""
import math
from typing import Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func
from fastapi import HTTPException
from app.models.user import User, UserStatus, VibeRole
from app.schemas.v1.user import (
    UserCreate, 
    UserUpdate, 
    UserFilter
)
import logging

class UserService:
    """Service class for user operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def create_user(self, user_data: UserCreate) -> User:
        """Create a new user"""
        # Check if user already exists by parent_user_id or email
        existing_user = self.db.query(User).filter(
            or_(
                User.parent_user_id == user_data.parent_user_id,
                User.email == user_data.email
            )
        ).first()
        if existing_user:
            return existing_user
        # if existing_user:
        #     raise HTTPException(
        #         status_code=400,
        #         detail="User with this parent_user_id or email already exists"
        #     )
        
        # Create the user
        db_user = User(
            parent_user_id=user_data.parent_user_id,
            parent_username=user_data.parent_username,
            email=user_data.email,
            display_name=user_data.display_name,
            avatar_url=user_data.avatar_url,
            bio=user_data.bio,
            parent_role=user_data.parent_role,
            vibe_role=user_data.vibe_role,
            vibe_permissions=user_data.vibe_permissions,
            status=UserStatus.ACTIVE,
            is_verified=True  # Verified through parent system
        )
        
        self.db.add(db_user)
        self.db.commit()
        self.db.refresh(db_user)
        
        return db_user
    
    def get_user_id(self, user_id: Optional[int] = None, username: Optional[str] = None) -> Optional[int]:
        """Return user_id based on user_id or username"""
        query = self.db.query(User)
        if user_id is not None:
            user = query.filter(User.id == user_id).first()
        elif username is not None:
            user = query.filter(User.parent_user_id == username).first()
        else:
            return None
        return user.id if user else None
    
    def get_user_from_user_info(self, user_info: dict) -> User:
        """
        Get a user from the database using user_info dict.
        Extracts parent_user_id from 'sub' field.
        Assumes 'sub' format: 'user:<parent_user_id>:...'
        Raises HTTPException if user not found or invalid data.
        """
        # Validate input parameter
        if not user_info or not isinstance(user_info, dict):
            logging.warning("Invalid user_info provided: not a dict or None")
            raise HTTPException(status_code=401, detail="Invalid authentication token format")
            
        sub = user_info.get('sub')
        logging.debug(f"Extracting user from sub field: {sub}")
        
        # Validate sub field exists and has correct format
        if not sub:
            logging.warning("No 'sub' field found in user_info")
            raise HTTPException(status_code=401, detail="Invalid authentication token: missing sub field")
            
        if not isinstance(sub, str):
            logging.warning(f"Invalid 'sub' field type: {type(sub)}, expected string")
            raise HTTPException(status_code=401, detail="Invalid authentication token: malformed sub field")
            
        if not sub.startswith('user:'):
            logging.warning(f"Invalid 'sub' format: {sub}, expected format 'user:...'")
            raise HTTPException(status_code=401, detail="Invalid authentication token: incorrect sub format")
            
        # Parse parent_user_id from sub field
        parts = sub.split(':')
        if len(parts) < 2:
            logging.warning(f"Invalid 'sub' structure: {sub}, insufficient parts after split")
            raise HTTPException(status_code=401, detail="Invalid authentication token: malformed sub structure")
            
        parent_user_id = parts[1].strip()
        if not parent_user_id:
            logging.warning("Empty parent_user_id extracted from sub field")
            raise HTTPException(status_code=401, detail="Invalid authentication token: empty user identifier")
            
        logging.info(f"Looking up user with parent_user_id: {parent_user_id}")
        
        # Get user from database
        user = self.get_user_by_parent_id(parent_user_id)
        
        if user:
            logging.info(f"✅ User found: ID={user.id}, parent_user_id={parent_user_id}")
            return user
        else:
            logging.warning(f"❌ No user found with parent_user_id: {parent_user_id}")
            raise HTTPException(status_code=401, detail="User not found or access denied")

    def get_user(self, user_id: int) -> Optional[User]:
        """Get a user by ID"""
        return self.db.query(User).filter(User.id == user_id).first()
    
    def get_user_by_parent_id(self, parent_user_id: str) -> Optional[User]:
        """Get a user by parent user ID"""
        return self.db.query(User).filter(User.parent_user_id == parent_user_id).first()
    
    def get_user_by_email(self, email: str) -> Optional[User]:
        """Get a user by email"""
        return self.db.query(User).filter(User.email == email).first()
    
    def get_users(
        self, 
        filters: Optional[UserFilter] = None
    ) -> Tuple[List[User], int]:
        """Get users with filtering and pagination"""
        
        query = self.db.query(User)
        logging.info("users......")
        # Apply filters
        if filters:
            # Search filter
            if filters.search:
                search_term = f"%{filters.search}%"
                query = query.filter(
                    or_(
                        User.display_name.ilike(search_term),
                        User.parent_username.ilike(search_term),
                        User.email.ilike(search_term)
                    )
                )
            
            # Status filter
            if filters.status:
                query = query.filter(User.status == filters.status)
            
            # Role filter
            if filters.vibe_role:
                query = query.filter(User.vibe_role == filters.vibe_role)
            
            # Admin filter
            if filters.is_admin is not None:
                if filters.is_admin:
                    # Users who are admin either by parent role or vibe role
                    query = query.filter(
                        or_(
                            User.parent_role.in_(['admin', 'super_admin', 'administrator']),
                            User.vibe_role == VibeRole.ADMIN
                        )
                    )
                else:
                    # Non-admin users
                    query = query.filter(
                        and_(
                            ~User.parent_role.in_(['admin', 'super_admin', 'administrator']),
                            User.vibe_role != VibeRole.ADMIN
                        )
                    )
        
        # Get total count
        total = query.count()
        
        # Order by created_at desc (must be before pagination)
        query = query.order_by(User.created_at.desc())
        
        # Apply pagination
        if filters:
            offset = (filters.page - 1) * filters.size
            query = query.offset(offset).limit(filters.size)
        
        users = query.all()
        return users, total
    
    def update_user(self, user_id: int, user_data: UserUpdate) -> Optional[User]:
        """Update a user"""
        user = self.get_user(user_id)
        if not user:
            return None
        
        # Update fields
        for field, value in user_data.dict(exclude_unset=True).items():
            setattr(user, field, value)
        
        self.db.commit()
        self.db.refresh(user)
        
        return user
    
    def delete_user(self, user_id: int) -> bool:
        """Delete a user (soft delete by setting status to inactive)"""
        user = self.get_user(user_id)
        if not user:
            return False
        
        # Soft delete by changing status
        user.status = UserStatus.INACTIVE
        self.db.commit()
        
        return True
    
    def sync_user_from_parent(self, parent_user_data: dict) -> User:
        """Sync user data from parent system (for federated auth)"""
        parent_user_id = parent_user_data.get('parent_user_id')
        
        if not parent_user_id:
            raise HTTPException(status_code=400, detail="parent_user_id is required")
        
        # Check if user exists
        user = self.get_user_by_parent_id(parent_user_id)
        
        if user:
            # Update existing user
            user.parent_username = parent_user_data.get('parent_username', user.parent_username)
            user.email = parent_user_data.get('email', user.email)
            user.display_name = parent_user_data.get('display_name', user.display_name)
            user.avatar_url = parent_user_data.get('avatar_url', user.avatar_url)
            user.parent_role = parent_user_data.get('parent_role', user.parent_role)
            user.last_sync_at = func.now()
            
            self.db.commit()
            self.db.refresh(user)
        else:
            # Create new user
            user_create = UserCreate(
                parent_user_id=parent_user_id,
                parent_username=parent_user_data.get('parent_username', ''),
                email=parent_user_data.get('email', ''),
                display_name=parent_user_data.get('display_name'),
                avatar_url=parent_user_data.get('avatar_url'),
                parent_role=parent_user_data.get('parent_role')
            )
            user = self.create_user(user_create)
        
        return user
    
    def increment_api_usage(self, user_id: int, count: int = 1) -> bool:
        """Increment user's API usage count"""
        user = self.get_user(user_id)
        if not user:
            return False
        
        user.api_requests_count += count
        self.db.commit()
        
        return True
    
    def reset_api_usage(self, user_id: int) -> bool:
        """Reset user's API usage count (for monthly reset)"""
        user = self.get_user(user_id)
        if not user:
            return False
        
        user.api_requests_count = 0
        self.db.commit()
        
        return True
    
    def get_user_stats(self) -> dict:
        """Get user statistics"""
        total_users = self.db.query(func.count(User.id)).scalar()
        active_users = self.db.query(func.count(User.id)).filter(
            User.status == UserStatus.ACTIVE
        ).scalar()
        admin_users = self.db.query(func.count(User.id)).filter(
            or_(
                User.parent_role.in_(['admin', 'super_admin', 'administrator']),
                User.vibe_role == VibeRole.ADMIN
            )
        ).scalar()
        
        return {
            "total_users": total_users,
            "active_users": active_users,
            "admin_users": admin_users,
            "inactive_users": total_users - active_users
        }
