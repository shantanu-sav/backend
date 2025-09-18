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
    ProjectGenerationList
)
from app.services.v1.project_service import ProjectService
import logging
import traceback
router = APIRouter(prefix="/projects", tags=["projects"])


def resolve_project_id(project_identifier: str, service: ProjectService, user_info: dict) -> int:
    """
    Resolve project identifier to integer ID.
    Accepts both integer ID and UID string.
    """
    try:
        # Try to parse as integer first
        return int(project_identifier)
    except ValueError:
        # If not an integer, treat as UID and resolve to ID
        project = service.get_project_by_uid(project_identifier, user_info=user_info)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.id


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
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Page size"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get projects with filtering and pagination"""
    service = ProjectService(db)
    
    # Create filter object
    filters = ProjectFilter(
        workspace_id=workspace_id,
        project_type=project_type,
        status=status,
        search=search,
        owner_id=999 if owner_only else None,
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


@router.get("/{project_identifier}", response_model=ProjectResponse)
async def get_project(
    project_identifier: str,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get a project by ID or UID"""
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    project = service.get_project(project_id, user_info=user_info)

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
    project_id = resolve_project_id(project_identifier, service, user_info)
    print ("ppppproject.  ", project_id)
    # # Check if user has permission to update
    # if not service.can_user_update_project(project_id, 999):
    #     raise HTTPException(status_code=403, detail="Access denied")
    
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
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has permission to delete
    if not service.can_user_delete_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    success = service.delete_project(project_id, 999)
    
    if not success:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return {"message": "Project deleted successfully"}


@router.post("/{project_identifier}/generations", response_model=ProjectGenerationResponse)
async def create_project_generation(
    project_identifier: str,
    generation_data: ProjectGenerationCreate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Create a new project generation/version"""
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has access to the project
    if not service.can_user_access_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    generation = service.create_project_generation(project_id, generation_data, 999)
    
    if not generation:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return generation


@router.get("/{project_identifier}/generations", response_model=ProjectGenerationList)
async def get_project_generations(
    project_identifier: str,
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=50, description="Page size"),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get project generations/versions with pagination"""
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has access to the project
    if not service.can_user_access_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    generations, total = service.get_project_generations(project_id, status, page, size)
    
    pages = math.ceil(total / size) if total > 0 else 0
    
    return ProjectGenerationList(
        generations=generations,
        total=total,
        page=page,
        size=size,
        pages=pages
    )


@router.get("/{project_identifier}/generations/{generation_id}", response_model=ProjectGenerationResponse)
async def get_project_generation(
    project_identifier: str,
    generation_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get a specific project generation"""
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has access to the project
    if not service.can_user_access_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    generation = service.get_project_generation(generation_id)
    
    if not generation or generation.project_id != project_id:
        raise HTTPException(status_code=404, detail="Generation not found")
    
    return generation


@router.put("/{project_identifier}/generations/{generation_id}", response_model=ProjectGenerationResponse)
async def update_project_generation(
    project_identifier: str,
    generation_id: int,
    generation_data: ProjectGenerationCreate,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Update a project generation"""
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has permission to update the project
    if not service.can_user_update_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    generation = service.update_project_generation(generation_id, generation_data, 999)
    
    if not generation or generation.project_id != project_id:
        raise HTTPException(status_code=404, detail="Generation not found")
    
    return generation


@router.delete("/{project_identifier}/generations/{generation_id}")
async def delete_project_generation(
    project_identifier: str,
    generation_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Delete a project generation"""
    service = ProjectService(db)
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has permission to update the project
    if not service.can_user_update_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    success = service.delete_project_generation(generation_id, 999)
    
    if not success:
        raise HTTPException(status_code=404, detail="Generation not found")
    
    return {"message": "Project generation deleted successfully"}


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
    project_id = resolve_project_id(project_identifier, service, user_info)
    
    # Check if user has access to the original project
    if not service.can_user_access_project(project_id, 999):
        raise HTTPException(status_code=403, detail="Access denied")
    
    cloned_project = service.clone_project(project_id, new_name, 999, workspace_id)
    
    if not cloned_project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    return cloned_project


@router.get("/workspace/{workspace_id}/stats")
async def get_workspace_project_stats(
    workspace_id: int,
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get project statistics for a workspace"""
    service = ProjectService(db)
    
    # Check if user has access to the workspace
    # This should use workspace service to check access, but for now we'll check if user has any projects in workspace
    filters = ProjectFilter(workspace_id=workspace_id, page=1, size=1)
    _, total = service.get_projects(filters, 999)
    
    if total == 0:
        # Check if workspace exists and user has access by trying to create a dummy project (without actually creating)
        # For now, we'll just assume they have access if they're querying
        pass
    
    stats = service.get_workspace_project_stats(workspace_id)
    return stats


@router.get("/stats/overview")
async def get_project_stats_overview(
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """Get project statistics overview for current user"""
    service = ProjectService(db)
    stats = service.get_user_project_stats(user_info=user_info)
    return stats
