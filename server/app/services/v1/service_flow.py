import sys
from app.models import User, Workspace, Project
from app.models.database import SessionLocal
from app.services.v1.user_service import UserService
from app.services.v1.workspace_service import WorkspaceService
from app.schemas.v1.user import UserCreate
from app.schemas.v1.workspace import WorkspaceCreate
from app.services.v1.project_service import ProjectService
from app.schemas.v1.project import ProjectCreateInitialize

from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
import re
import time
import hashlib
        

def parse_user_string(s):
    parts = s.split(':')
    
    if len(parts) != 5 or parts[0] != 'user':
        raise ValueError("Invalid format")
    
    return {
        'entity': parts[0],
        'parent_user_id': parts[1],
        'uuid': parts[2],
        'role': parts[3],
        'status': parts[4]
    }

def intialize_flow(user_data: Dict[str, Any], user_info: dict, db: Optional[Session] = None, idempotency_key: Optional[str] = None) -> Dict[str, int]:
    """
    Creates a user, workspace, project, and establishes relations among them.
    
    :param user_data: dict with user details (e.g., {'name': ..., 'email': ...})
    :param user_info: JWT user information
    :param db: Optional database session
    :param idempotency_key: Optional idempotency key for audit trail
    :return: dict with created objects' IDs
    
    Flow:
    1) create user if not exists
    2) create a workspace for user
    3) create a project for user
    
    This is just called once when we have a new user or existing user to create a project.
    
    Note: Idempotency is handled automatically by IdempotencyMiddleware.
    The idempotency_key parameter is optional and only used to store in database for audit.
    """
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"🔧 SERVICE_FLOW Function called with idempotency_key: {idempotency_key}")
    
    # Create database session
    if db is None:
        db = SessionLocal()
        logger.info(f"🔧 SERVICE_FLOW Created new database session")
    try:
        # Create User
        #check user_data contains same user_id as jwt add
        user_details = parse_user_string(user_info.get("sub",""))
        if user_data.get("parent_user_id") != user_details["parent_user_id"]:
            raise ValueError("User ID mismatch between token and provided data")
        service = UserService(db)
        workspace_service = WorkspaceService(db)
        
        user_create = UserCreate(**user_data)
        user = service.create_user(user_create)

        # Create a safe unique suffix from email
        email_hash = hashlib.md5(user.email.encode()).hexdigest()[:8]
        unique_suffix = email_hash
        
        workspace_name = f"{user.display_name}'s Workspace"
        # Clean the workspace name and make it slug-friendly
        workspace_slug = re.sub(r'[^a-zA-Z0-9]+', '-', workspace_name.lower()).strip('-')
        workspace_slug = f"{workspace_slug}-{unique_suffix}"  # Make it unique
        
        workspace_create = WorkspaceCreate(
            name=workspace_name,
            slug=workspace_slug,
            owner_id=user.id
        )
        workspace = workspace_service.create_workspace(workspace_create, user_id=user.id)

        # Create Project and relate to Workspace
        # Clean project name and make it slug-friendly
        project_service = ProjectService(db) 
        projcreate = ProjectCreateInitialize(
            workspace_id=workspace.id,
            creator_id=user.id,
            prompt=user_data.get("project_prompt","")
        )
        project = project_service.create_project(projcreate, user_info=user_info, initialize=True)
        db.flush()  # Get project.id 
        
        # Store idempotency key in project for audit trail (optional)
        logger.info(f"📝 SERVICE_FLOW Received idempotency_key parameter: {idempotency_key}")
        if idempotency_key:
            logger.info(f"💾 Storing idempotency_key in project: {idempotency_key}")
            project.idempotency_key = idempotency_key
            db.add(project)
            logger.info(f"✅ Project updated with idempotency_key: {project.idempotency_key}")
        else:
            logger.warning(f"⚠️ No idempotency_key provided, skipping storage")

        db.commit()
        logger.info(f"✅ Database committed, project_uid: {project.project_uid}")

        return {
            "user_id": user.id,
            "workspace_id": workspace.id,
            "project_uid": project.project_uid,
            "project_name": project.name
        }
    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()