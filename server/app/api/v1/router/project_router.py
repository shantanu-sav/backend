"""
Project API routes for CRUD operations
"""
import math
from typing import Optional, Union
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.models.database import get_db
from app.core.security import verify_token
from app.models.user import User
from app.schemas.v1.project import (
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    ProjectList,
    ProjectFilter,
    ProjectGenerationCreate,
    ProjectGenerationResponse,
    ProjectGenerationList,
    DevModeUpdate,
    DevModeResponse,
    PublishedProjectInfo,
    PublishedProjectsList
)
from app.services.v1.project_service import ProjectService
import logging
import traceback
router = APIRouter(prefix="/projects", tags=["projects"])



@router.post("/", response_model=ProjectResponse)
async def create_project(
    project_data: ProjectCreate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
    
):
    """Create a new project"""
    logging.info(f"user_info: {user_info}")
    service = ProjectService(db)
    project = service.create_project(project_data, user_info)
    return project


@router.get("/", response_model=ProjectList)
async def get_projects(
    workspace_id: Optional[int] = Query(None, description="Filter by workspace ID"),
    project_type: Optional[str] = Query(None, description="Filter by project type"),
    status: Optional[str] = Query(None, description="Filter by status"),
    search: Optional[str] = Query(None, description="Search in name and description"),
    owner_only: bool = Query(False, description="Show only projects owned by current user"),
    deployment_status: Optional[str] = Query(None, description="Filter by deployment status (pending, building, deployed, failed, inactive)"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get projects with filtering and pagination"""
    
    # Validate user_info
    if not user_info:
        logging.error("Authentication required - no user_info provided for get_projects")
        raise HTTPException(status_code=404, detail="Project User not found")
    
    # Additional validation for user_info structure
    if not isinstance(user_info, dict) or not user_info.get('sub'):
        logging.error(f"Authentication required - invalid user_info structure: {user_info}")
        raise HTTPException(status_code=404, detail="Project User not found")
    
    service = ProjectService(db)
    
    # Create filter object
    filters = ProjectFilter(
        workspace_id=workspace_id,
        project_type=project_type,
        status=status,
        search=search,
        owner_id=999 if owner_only else None,
        deployment_status=deployment_status,
        page=page,
        size=size
    )
    logging.info(f"user_info only: {user_info}, type(user_info): {type(user_info)}")
    try:
        projects, total = service.get_projects(user_info=user_info, filters=filters)
    except Exception as e:
        logging.error(f"Stacktrace: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Internal Server Error")

    pages = math.ceil(total / size) if total > 0 else 0
    
    return ProjectList(
        projects=projects,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.get("/published", response_model=PublishedProjectsList)
async def get_published_projects(
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Get all published projects with their UIDs, published status, and URLs.
    Returns only projects that the authenticated user has access to.
    """
    from app.models.project import Project
    from app.services.v1.user_service import UserService
    
    # Validate user authentication
    if not user_info or not isinstance(user_info, dict) or not user_info.get('sub'):
        logging.error(f"Authentication required - invalid user_info: {user_info}")
        raise HTTPException(status_code=401, detail="Authentication required")
    
    user_service = UserService(db)
    user = user_service.get_user_from_user_info(user_info)
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Query published projects that belong to workspaces the user has access to
    published_projects = (
        db.query(Project)
        .filter(
            Project.is_published == True,
            Project.is_deleted == False,
            Project.creator_id == user.id
        )
        .order_by(Project.published_at.desc())
        .all()
    )
    
    # Convert to response format
    projects_info = [
        PublishedProjectInfo(
            project_uid=project.project_uid,
            is_published=project.is_published,
            published_url=project.published_url,
            published_at=project.published_at
        )
        for project in published_projects
    ]
    
    return PublishedProjectsList(
        projects=projects_info,
        total=len(projects_info)
    )


@router.get("/{project_identifier}", response_model=ProjectResponse)
async def get_project(
    project_identifier: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get a project by ID or UID"""
    # Validate user_info
    if not user_info:
        logging.error("Authentication required - no user_info provided for get_project")
        raise HTTPException(status_code=404, detail="Project User not found")
    
    # Validate project_identifier
    if not project_identifier or not project_identifier.strip():
        logging.error("Empty project_identifier provided")
        raise HTTPException(status_code=400, detail="Project identifier is required")
    
    service = ProjectService(db)
    project_id = service.resolve_project_id(project_identifier, user_info)
    project, user_id = service.get_project_user_info(project_id, user_info=user_info)

    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return project


@router.put("/{project_identifier}", response_model=ProjectResponse)
async def update_project(
    project_identifier: str,
    project_data: ProjectUpdate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Update a project"""
    service = ProjectService(db)
    project_id = service.resolve_project_id(project_identifier, user_info)

    # # Check if user has permission to update
    # if not service.can_user_update_project(project_id, 999):
    #     raise HTTPException(status_code=403, detail="Access denied")
    #TODO Check if project belongs to user
    project = service.update_project(project_id, project_data, user_info=user_info )
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return project


@router.delete("/{project_identifier}")
async def delete_project(
    project_identifier: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Delete a project"""
    # Validate user_info
    if not user_info:
        logging.error("Authentication required - no user_info provided for delete_project")
        raise HTTPException(status_code=404, detail="Project User not found")
    
    # Validate project_identifier
    if not project_identifier or not project_identifier.strip():
        logging.error("Empty project_identifier provided")
        raise HTTPException(status_code=400, detail="Project identifier is required")
    
    service = ProjectService(db)
    project_id = service.resolve_project_id(project_identifier, user_info)

    # Check if user has permission to delete
    # if not service.can_user_delete_project(project_id, user_info):
    #     raise HTTPException(status_code=403, detail="Access denied")

    success = service.delete_project(project_id, user_info)
    
    if not success:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return {"message": "Project deleted successfully"}


@router.get("/{project_uid}/domains")
async def get_project_domains(
    project_uid: str,
    additional_context: Optional[str] = None,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get domains for a project by UID. Optional additional_context parameter to add more context for domain generation."""
    service = ProjectService(db)
    domains = service.get_project_domains(project_uid, user_info, additional_context)
    
    if domains is None:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return {
        "success": True,
        "project_uid": project_uid,
        "domains": domains,
        "count": len(domains)
    }


@router.post("/{project_identifier}/clone", response_model=ProjectResponse)
async def clone_project(
    project_identifier: str,
    new_name: str = Query(..., description="Name for the cloned project"),
    workspace_id: Optional[int] = Query(None, description="Workspace ID for the clone"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Clone a project"""
    service = ProjectService(db)
    project_id = service.resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has access to the original project
    if not service.can_user_access_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    cloned_project = service.clone_project(project_id, new_name, 999, workspace_id)
    
    if not cloned_project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return cloned_project


@router.put("/{project_uid}/devmode", response_model=DevModeResponse)
async def update_dev_mode(
    project_uid: str,
    dev_mode_data: DevModeUpdate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Enable or disable dev mode for a project.
    
    Dev mode enables backend features (database, external APIs like Stripe, Google Analytics).
    When disabled, only frontend-only apps are generated.
    """
    service = ProjectService(db)
    project = service.update_dev_mode(project_uid, dev_mode_data.dev_mode, user_info)
    
    return DevModeResponse(
        project_uid=project.project_uid,
        dev_mode=project.dev_mode,
        message=f"Dev mode {'enabled' if project.dev_mode else 'disabled'} successfully",
        updated_at=project.updated_at
    )
