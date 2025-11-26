"""
Project service for CRUD operations and business logic
"""
from fastapi import HTTPException, status
import re
from typing import Optional, List, Tuple
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import and_, or_, func, text
from fastapi import HTTPException
from app.models.project import Project, ProjectGeneration, ProjectStatus, GenerationStatus
from app.models.workspace import Workspace
from app.models.user import User
from app.models.deployment import Deployment, DeploymentStatus
from app.models.database import get_db
from app.services.v1.user_service import UserService
from app.core.constants import MAX_PROJECTS_PER_USER, MAX_REQUESTS_PER_PROJECT
from app.schemas.v1.project import (
    ProjectCreate, 
    ProjectCreateInitialize,
    ProjectUpdate, 
    ProjectFilter,
    ProjectGenerationCreate
)
from app.utils.model_manager import ModelManager
from app.prompts.v1.name_generation import get_project_name_generation_prompt
from app.prompts.v1.ai_domains import get_ai_domains_prompt
from app.services.v1.ai_log_service import log_ai_api_call
import logging
import random

class ProjectService:
    """Service class for project operations"""
    
    def __init__(self, db: Session):
        self.db = db

    def create_project(self, project_data: ProjectCreateInitialize, user_info: dict, initialize: bool = False) -> Project:
        """Create a new project"""
        # user current_user, to get user_id
        if not user_info:
            raise HTTPException(status_code=401, detail="Authentication required")
        
        user = UserService(self.db).get_user_from_user_info(user_info=user_info)
        creator_id = user.id
        logging.info(f"creator_id: {creator_id}")
            # Check project limit for user
        projects, user_project_count = self.get_projects(user_info=user_info)
        logging.info (f"user_project_count {user_project_count}" )

        if user_project_count >= MAX_PROJECTS_PER_USER:
            raise HTTPException(
                status_code=429, 
                detail=f"Project limit exceeded. Maximum {MAX_PROJECTS_PER_USER} projects allowed per user."
            )
        # Check if workspace exists and user has access
        workspace = self.db.query(Workspace).filter(Workspace.id == project_data.workspace_id).first()
        if not workspace:
            raise HTTPException(status_code=404, detail="Workspace not found")
        
        # Check if user has access to workspace (owner or member)
        if workspace.owner_id != creator_id:
            # TODO: Check if user is member of workspace
            # For now, only allow workspace owner to create projects
            raise HTTPException(status_code=403, detail="Access denied to workspace")
        #generate project name by llm
        logging.info(f"Project data before name generation: {project_data}")
        # Store the generation metadata to log after project creation
        project_data.name, name_generation_metadata = self._generate_project_name_with_metadata(project_data.prompt)
        # Check for duplicate project - same name within the same workspace
        logging.info(f"Checking for existing project with name: {project_data.name} in workspace {project_data.workspace_id}")
        existing_project = self.db.query(Project).filter(
            and_(
                Project.name == project_data.name,
                Project.workspace_id == project_data.workspace_id
            )
        ).first()
        
        if existing_project and initialize == False:
            raise HTTPException(
                status_code=409, 
                detail=f"Project with name '{project_data.name}' already exists in this workspace"
            )
        project_data.name = project_data.name + "-" + str(random.randint(1, 9999))  # Add random number at end

        # Generate slug from name
        slug = self._generate_slug(project_data.name, project_data.workspace_id)
        
        # Create the project
        db_project = Project(
            name=project_data.name,
            slug=slug,
            description=project_data.description,
            project_type=project_data.project_type,
            original_prompt=project_data.prompt,
            tags=project_data.tags,
            project_metadata=project_data.project_metadata,
            workspace_id=project_data.workspace_id,
            creator_id=creator_id,
            status=ProjectStatus.DRAFT
        )
        
        self.db.add(db_project)
        self.db.commit()
        self.db.refresh(db_project)
        
        # Log the AI API call with the project_uid now that we have it
        if name_generation_metadata:
            log_ai_api_call(
                db=self.db,
                user_id=creator_id,
                ai_provider=name_generation_metadata.get("provider", "openai"),
                model=name_generation_metadata.get("model_name", "gpt-4.1"),
                prompt_type="project_name_generation",
                execution_seconds=name_generation_metadata.get("execution_time", 0.0),
                input_tokens=name_generation_metadata.get("input_tokens"),
                output_tokens=name_generation_metadata.get("output_tokens"),
                project_uid=db_project.project_uid
            )
        
        return db_project
    
    def get_project_user_info(self, project_id: int, user_info: dict) -> Optional[Project]:
        """Get a project by ID with access control"""
        project = self.db.query(Project).options(
            joinedload(Project.workspace),
            joinedload(Project.creator)
        ).filter(
            and_(
                Project.id == project_id,
                Project.is_deleted == False  # Exclude deleted projects
            )
        ).first()
        
        if not project:
            return None
        user_id = UserService(self.db).get_user_from_user_info(user_info=user_info).id
        logging.info(f"user_id only: {user_id}")
        # Check access - creator, workspace owner, or workspace member
        if not self._check_project_access(project, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        return project, user_id
    
    def get_project_by_uid(self, project_uid: str, user_id: dict) -> Optional[Project]:
        """Get a project by UID with access control"""
        project = self.db.query(Project).options(
            joinedload(Project.workspace),
            joinedload(Project.creator)
        ).filter(
            and_(
                Project.project_uid == project_uid,
                Project.is_deleted == False  # Exclude deleted projects
            )
        ).first()
        
        if not project:
            return None

        # Check access - creator, workspace owner, or workspace member
        if not self._check_project_access(project, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        return project

    def get_project_by_uuid_and_user_id(self, project_uid: str, user_id: int) -> Optional[Project]:
        """Get a project by UID with access control"""
        project = self.db.query(Project).options(
            joinedload(Project.workspace),
            joinedload(Project.creator)
        ).filter(
            and_(
                Project.project_uid == project_uid,
                Project.is_deleted == False  # Exclude deleted projects
            )
        ).first()
        
        if not project:
            return None
        
        logging.info(f"user_id for UID lookup: {user_id}")
        
        # Check access - creator, workspace owner, or workspace member
        if not self._check_project_access(project, user_id):
            raise HTTPException(status_code=403, detail="Access denied")
        
        return project
    
    def get_projects(
        self, 
        user_info: dict,
        filters: Optional[ProjectFilter] = None
    ) -> Tuple[List[Project], int]:
        """Get projects with filtering and pagination"""
        
        query = self.db.query(Project).options(
            joinedload(Project.workspace),
            joinedload(Project.creator),
            joinedload(Project.deployments)
        )
        user_id = UserService(self.db).get_user_from_user_info(user_info=user_info).id
        logging.info(f"user_id only: {user_id}")
        
        # Filter out deleted projects (soft delete)
        query = query.filter(Project.is_deleted == False)

        # Base access filter - user can see projects they created or from workspaces they have access to
        query = query.join(Workspace).filter(
            or_(
                Project.creator_id == user_id,
                Workspace.owner_id == user_id,
                # TODO: Add workspace member check 
                # we need to list projects of Member as well.
            )
        )
        
        # Create subquery to check for deployed projects (avoids duplicates from multiple deployments)
        deployed_projects_subquery = self.db.query(Deployment.project_id).filter(
            Deployment.status == DeploymentStatus.DEPLOYED
        ).subquery()
        
        # Filter to show only projects that have at least one deployed deployment
        query = query.filter(Project.id.in_(
            self.db.query(deployed_projects_subquery.c.project_id)
        ))
        
        # Apply filters
        if filters:
            # Search filter
            if filters.search:
                search_term = f"%{filters.search}%"
                query = query.filter(
                    or_(
                        Project.name.ilike(search_term),
                        Project.description.ilike(search_term)
                    )
                )
            
            # Project type filter
            if filters.project_type:
                query = query.filter(Project.project_type == filters.project_type)
            
            # Status filter
            if filters.status:
                query = query.filter(Project.status == filters.status)
            
            # Workspace filter
            if filters.workspace_id:
                query = query.filter(Project.workspace_id == filters.workspace_id)
            
            # Creator filter
            if filters.creator_id:
                query = query.filter(Project.creator_id == filters.creator_id)
            
            # Published filter
            if filters.is_published is not None:
                query = query.filter(Project.is_published == filters.is_published)
            
            # Tags filter
            if filters.tags:
                for tag in filters.tags:
                    query = query.filter(Project.tags.contains([tag]))
        
        # Order by updated_at desc BEFORE pagination
        query = query.order_by(Project.updated_at.desc())
        
        # Get total count
        total = query.count()
        
        # Apply pagination
        if filters:
            offset = (filters.page - 1) * filters.size
            query = query.offset(offset).limit(filters.size)
        
        projects = query.all()
        return projects, total
    
    def update_project(self, project_id, project_data: ProjectUpdate, user_info: dict = None, internal_update: bool = False) -> Optional[Project]:
        """Update a project"""
        
        if internal_update:
            project = self.db.query(Project).filter(Project.project_uid == project_id).first()
            if not project:
                return None
        else:
            project, user_id = self.get_project_user_info(project_id, user_info=user_info)
            if not project:
                return None
            # # Check if user can edit (creator or workspace owner)
            if project.creator_id != user_id and project.workspace.owner_id != user_id:
                raise HTTPException(status_code=403, detail="Access denied")
        
        # Update fields
        update_data = project_data.dict(exclude_unset=True)
        for field, value in update_data.items():
            if field == 'name' and value != project.name:
                # Check for duplicate project name within the same workspace
                existing_project = self.db.query(Project).filter(
                    and_(
                        Project.name == value,
                        Project.workspace_id == project.workspace_id,
                        Project.id != project.id  # Exclude current project using actual project.id
                    )
                ).first()
                
                if existing_project:
                    raise HTTPException(
                        status_code=409, 
                        detail=f"A project with name '{value}' already exists in this workspace"
                    )
                
                # Update slug if name changed
                project.slug = self._generate_slug(value, project.workspace_id)
            setattr(project, field, value)
        
        self.db.commit()
        self.db.refresh(project)
        
        return project

    def delete_project(self, project_id: int, user_info: dict) -> bool:
        """Soft delete a project by setting is_deleted flag"""
        
        project, user_id = self.get_project_user_info(project_id, user_info)
        if not project:
            return False
        
        # Check if user can delete (creator or workspace owner)
        if project.creator_id != user_id and project.workspace.owner_id != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Check if project is already deleted
        if project.is_deleted:
            raise HTTPException(status_code=404, detail="Project already deleted")
        
        try:
            # Soft delete by setting is_deleted flag
            project.is_deleted = True
            
            self.db.commit()
            
            logging.info(f"Successfully soft deleted project {project_id}")
            return True
            
        except Exception as e:
            # Rollback transaction on any error
            self.db.rollback()
            logging.error(f"Failed to delete project {project_id}: {e}")
            raise HTTPException(
                status_code=500, 
                detail=f"Database operation failed: {str(e)}"
            )
    
    def publish_project(self, project_id: int, user_id: int, published_url: str) -> Optional[Project]:
        """Publish a project"""
        project = self.get_project(project_id, user_id)
        if not project:
            return None
        
        # Check if user can publish (creator or workspace owner)
        if project.creator_id != user_id and project.workspace.owner_id != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        project.is_published = True
        project.published_url = published_url
        project.published_at = func.now()
        project.status = ProjectStatus.PUBLISHED
        
        self.db.commit()
        self.db.refresh(project)
        
        return project
    
    def update_dev_mode(self, project_uid: str, dev_mode: bool, user_info: dict) -> Optional[Project]:
        """Enable or disable dev mode for a project"""
        
        try:
            # Get user ID
            user_id = UserService(self.db).get_user_from_user_info(user_info=user_info).id
        except Exception as e:
            logging.error(f"Failed to get user info: {e}")
            raise HTTPException(status_code=401, detail="Authentication required")
        
        # Get project by UID and verify user access
        project = self.get_project_by_uuid_and_user_id(project_uid, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Update dev mode status
        project.dev_mode = dev_mode
        
        try:
            self.db.commit()
            self.db.refresh(project)
            
            action = "enabled" if dev_mode else "disabled"
            logging.info(f"Successfully {action} dev_mode for project {project_uid}")
            return project
            
        except Exception as e:
            self.db.rollback()
            logging.error(f"Failed to update dev_mode for project {project_uid}: {e}")
            raise HTTPException(
                status_code=500, 
                detail=f"Failed to update dev mode: {str(e)}"
            )
    
    def unpublish_project(self, project_id: int, user_id: int) -> Optional[Project]:
        """Unpublish a project"""
        project = self.get_project(project_id, user_id)
        if not project:
            return None
        
        # Check if user can unpublish (creator or workspace owner)
        if project.creator_id != user_id and project.workspace.owner_id != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        project.is_published = False
        project.published_url = None
        project.published_at = None
        project.status = ProjectStatus.COMPLETED
        
        self.db.commit()
        self.db.refresh(project)
        
        return project
    
    # Project Generation methods
    def create_generation(self, generation_data: ProjectGenerationCreate, user_id: int) -> ProjectGeneration:
        """Create a new generation request"""
        
        # Check if project exists and user has access
        project = self.get_project(generation_data.project_id, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # Create the generation
        db_generation = ProjectGeneration(
            project_id=generation_data.project_id,
            prompt=generation_data.prompt,
            model_used=generation_data.model_used,
            status=GenerationStatus.PENDING,
            created_by_id=user_id
        )
        
        self.db.add(db_generation)
        self.db.commit()
        self.db.refresh(db_generation)
        
        return db_generation
    
    def get_project_generations(self, project_id: int, user_id: int) -> List[ProjectGeneration]:
        """Get all generations for a project"""
        
        # Check if project exists and user has access
        project = self.get_project(project_id, user_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        return self.db.query(ProjectGeneration).filter(
            ProjectGeneration.project_id == project_id
        ).order_by(ProjectGeneration.created_at.desc()).all()
    
    def _generate_slug(self, name: str, workspace_id: int) -> str:
        """Generate a unique slug for the project within the workspace"""
        # Create base slug from name
        base_slug = re.sub(r'[^a-zA-Z0-9-]', '-', name.lower())
        base_slug = re.sub(r'-+', '-', base_slug).strip('-')
        
        # Ensure slug is unique within workspace
        slug = base_slug
        counter = 1
        
        while self.db.query(Project).filter(
            and_(
                Project.slug == slug,
                Project.workspace_id == workspace_id
            )
        ).first():
            slug = f"{base_slug}-{counter}"
            counter += 1
        
        return slug
    
    def _check_project_access(self, project: Project, user_id: int) -> bool:
        """Check if user has access to project"""
        # Creator has access
        if project.creator_id == user_id:
            return True
        
        # Workspace owner has access
        if project.workspace.owner_id == user_id:
            return True
        
        # TODO: Check if user is workspace member
        
        return False
    
    def get_project_stats(self, user_id: int) -> dict:
        """Get project statistics for user"""
        total_projects = self.db.query(func.count(Project.id)).join(Workspace).filter(
            and_(
                Project.is_deleted == False,  # Exclude deleted projects
                or_(
                    Project.creator_id == user_id,
                    Workspace.owner_id == user_id
                )
            )
        ).scalar()
        
        published_projects = self.db.query(func.count(Project.id)).join(Workspace).filter(
            and_(
                Project.is_deleted == False,  # Exclude deleted projects
                Project.is_published is True,
                or_(
                    Project.creator_id == user_id,
                    Workspace.owner_id == user_id
                )
            )
        ).scalar()
        
        draft_projects = self.db.query(func.count(Project.id)).join(Workspace).filter(
            and_(
                Project.is_deleted == False,  # Exclude deleted projects
                Project.status == ProjectStatus.DRAFT,
                or_(
                    Project.creator_id == user_id,
                    Workspace.owner_id == user_id
                )
            )
        ).scalar()
        
        return {
            "total_projects": total_projects,
            "published_projects": published_projects,
            "draft_projects": draft_projects,
            "in_progress_projects": total_projects - published_projects - draft_projects
        }
    
    def resolve_project_id(self, project_identifier: str, user_info: dict) -> int:
        """
        Resolve project identifier to integer ID.
        Accepts both integer ID and UID string.
        """
        user_id = UserService(self.db).get_user_from_user_info(user_info=user_info).id
        logging.info(f"user_id for UID lookup: {user_id}")
        try:
            # Try to parse as integer first
            return int(project_identifier)
        except ValueError:
            # If not an integer, treat as UID and resolve to ID
            project = self.get_project_by_uid(project_identifier, user_id=user_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            return project.id

    def _generate_project_name_with_metadata(self, prompt: Optional[str]) -> Tuple[str, Optional[dict]]:
        """
        Generate a project name using OpenAI based on the project prompt.
        Returns tuple of (name, metadata) where metadata can be used for logging after project creation.
        """
        if not prompt:
            return "Untitled Project", None
        
        # Initialize model manager once for both methods
        model_manager = ModelManager()
        
        try:
            # Get the prompt from the dedicated prompts module
            logging.info(f"Generating project name for prompt: {prompt}")
            name_generation_prompt = get_project_name_generation_prompt(prompt)
            
            # Use OpenAI provider specifically for project name generation
            logging.info(f"Using OpenAI for project name generation {len(name_generation_prompt)} chars")
            generated_name, name_metadata = model_manager.query_model_question(name_generation_prompt, model_type="openai")
            
            # Clean up and validate the response
            cleaned_name = self._clean_and_validate_project_name(generated_name)
            return cleaned_name, name_metadata
            
        except Exception as e:
            logging.error(f"Error generating project name with OpenAI: {str(e)}")
            # Fallback to Claude using the same model manager instance
            return self._generate_fallback_name_with_metadata(prompt, name_generation_prompt, model_manager)
    
    def _generate_project_name(self, prompt: Optional[str], user_id: Optional[int] = None, project_uid: Optional[str] = None) -> str:
        """
        Generate a project name using OpenAI based on the project prompt.
        This method logs immediately and is used when project_uid is already available.
        For initialization flow, use _generate_project_name_with_metadata instead.
        """
        if not prompt:
            return "Untitled Project"
        
        # Initialize model manager once for both methods
        model_manager = ModelManager()
        
        try:
            # Get the prompt from the dedicated prompts module
            logging.info(f"Generating project name for prompt: {prompt}")
            name_generation_prompt = get_project_name_generation_prompt(prompt)
            
            # Use OpenAI provider specifically for project name generation
            logging.info(f"Using OpenAI for project name generation {len(name_generation_prompt)} chars")
            generated_name, name_metadata = model_manager.query_model_question(name_generation_prompt, model_type="openai")
            
            # Log the project name generation AI call
            if user_id:
                log_ai_api_call(
                    db=self.db,
                    user_id=user_id,
                    ai_provider=name_metadata.get("provider", "openai"),
                    model=name_metadata.get("model_name", "gpt-4.1"),
                    prompt_type="project_name_generation",
                    execution_seconds=name_metadata.get("execution_time", 0.0),
                    input_tokens=name_metadata.get("input_tokens"),
                    output_tokens=name_metadata.get("output_tokens"),
                    project_uid=project_uid
                )
            
            # Clean up and validate the response
            return self._clean_and_validate_project_name(generated_name)
            
        except Exception as e:
            logging.error(f"Error generating project name with OpenAI: {str(e)}")
            # Fallback to Claude using the same model manager instance
            return self._generate_fallback_name(prompt, name_generation_prompt, model_manager, user_id, project_uid)

    def _generate_fallback_name_with_metadata(self, prompt: str, name_generation_prompt: str = None, model_manager: ModelManager = None) -> Tuple[str, Optional[dict]]:
        """
        Generate a fallback project name when AI generation fails - uses Claude model.
        Returns tuple of (name, metadata) where metadata can be used for logging after project creation.
        """
        # Use provided model manager or create new one if called independently
        if model_manager is None:
            model_manager = ModelManager()
        
        # Generate prompt if not provided (for independent calls)
        if name_generation_prompt is None:
            name_generation_prompt = get_project_name_generation_prompt(prompt)
            
        try:    
            # Use Claude provider as fallback
            generated_name, fallback_metadata = model_manager.query_model_question(name_generation_prompt, model_type="claude")
            
            # Clean up and validate the response
            cleaned_name = self._clean_and_validate_project_name(generated_name)
            
            if cleaned_name and cleaned_name != "Generated Project":
                return cleaned_name, fallback_metadata
                
        except Exception as e:
            logging.error(f"Error generating fallback project name with Claude: {str(e)}")
        
        # Final fallback - extract key words from prompt
        words = re.findall(r'\b[a-zA-Z]{3,}\b', prompt.lower())
        if words:
            # Take first 2-3 meaningful words and capitalize
            key_words = [word.capitalize() for word in words[:3]]
            return " ".join(key_words) + " Project", None
        return "New Project", None

    def _generate_fallback_name(self, prompt: str, name_generation_prompt: str = None, model_manager: ModelManager = None, user_id: Optional[int] = None, project_uid: Optional[str] = None) -> str:
        """Generate a fallback project name when AI generation fails - uses Claude model"""
        # Use provided model manager or create new one if called independently
        if model_manager is None:
            model_manager = ModelManager()
        
        # Generate prompt if not provided (for independent calls)
        if name_generation_prompt is None:
            name_generation_prompt = get_project_name_generation_prompt(prompt)
            
        try:    
            # Use Claude provider as fallback
            generated_name, fallback_metadata = model_manager.query_model_question(name_generation_prompt, model_type="claude")
            
            # Log the fallback AI call
            if user_id:
                log_ai_api_call(
                    db=self.db,
                    user_id=user_id,
                    ai_provider=fallback_metadata.get("provider", "claude"),
                    model=fallback_metadata.get("model_name", "claude-sonnet-4"),
                    prompt_type="project_name_generation",
                    execution_seconds=fallback_metadata.get("execution_time", 0.0),
                    input_tokens=fallback_metadata.get("input_tokens"),
                    output_tokens=fallback_metadata.get("output_tokens"),
                    project_uid=project_uid
                )
            
            # Clean up and validate the response
            cleaned_name = self._clean_and_validate_project_name(generated_name)
            
            if cleaned_name and cleaned_name != "Generated Project":
                return cleaned_name
                
        except Exception as e:
            logging.error(f"Error generating fallback project name with Claude: {str(e)}")
        
        # Final fallback - extract key words from prompt
        words = re.findall(r'\b[a-zA-Z]{3,}\b', prompt.lower())
        if words:
            # Take first 2-3 meaningful words and capitalize
            key_words = [word.capitalize() for word in words[:3]]
            return " ".join(key_words) + " Project"
        return "New Project"
    
    def _clean_and_validate_project_name(self, generated_name: str) -> str:
        """Clean up and validate AI-generated project name"""
        # Clean up the response - remove quotes, extra whitespace, etc.
        cleaned_name = generated_name.strip().strip('"').strip("'").strip()
        
        # Validate the name length and format
        if len(cleaned_name) > 100:  # Reasonable length limit
            cleaned_name = cleaned_name[:100].rsplit(' ', 1)[0]  # Cut at word boundary
        
        return cleaned_name if cleaned_name else "Generated Project"
    
    def check_and_increment_request_count(self, project_uid: str, user_id: int) -> Project:
        """Check if project has reached request limit and increment count if allowed - OPTIMIZED VERSION"""
        
        # Single atomic operation with all checks combined - FASTEST approach
        result = self.db.execute(
            text("""
            UPDATE projects p
            SET requests_count = requests_count + 1,
                updated_at = CURRENT_TIMESTAMP
            FROM workspaces w
            WHERE p.project_uid = :project_uid 
            AND p.workspace_id = w.id
            AND p.is_deleted = false
            AND p.requests_count < :max_requests
            AND (p.creator_id = :user_id OR w.owner_id = :user_id)
            RETURNING p.id, p.name, p.requests_count, p.project_uid, p.workspace_id, p.creator_id
            """),
            {
                "project_uid": project_uid,
                "user_id": user_id,
                "max_requests": MAX_REQUESTS_PER_PROJECT
            }
        )
        
        row = result.fetchone()
        
        if not row:
            # Determine specific failure reason with minimal queries
            project_check = self.db.execute(
                text("""
                SELECT p.requests_count, p.creator_id, w.owner_id, p.is_deleted
                FROM projects p
                LEFT JOIN workspaces w ON p.workspace_id = w.id
                WHERE p.project_uid = :project_uid
                """),
                {"project_uid": project_uid}
            ).fetchone()
            
            if not project_check:
                raise HTTPException(status_code=404, detail="Project not found")
            
            if project_check.is_deleted:
                raise HTTPException(status_code=404, detail="Project not found")
                
            if project_check.creator_id != user_id and project_check.owner_id != user_id:
                raise HTTPException(status_code=403, detail="Access denied")
                
            if project_check.requests_count >= MAX_REQUESTS_PER_PROJECT:
                raise HTTPException(
                    status_code=429,
                    detail=f"Request limit exceeded. Maximum {MAX_REQUESTS_PER_PROJECT} requests allowed per project."
                )
        
        self.db.commit()
        
        # Return updated project object (fetch minimal data)
        return self.get_project_by_uuid_and_user_id(project_uid, user_id)
    
    def get_project_domains(self, project_uid: str, user_info: dict, additional_context: Optional[str] = None) -> Optional[list]:
        """Get domains for a project by UID with access control. Generate if not present."""
        user_id = UserService(self.db).get_user_from_user_info(user_info=user_info).id
        project = self.get_project_by_uuid_and_user_id(project_uid, user_id)
        db_session = None
        if not project:
            return None
        
        # Use project_summary first, then fallback to original_prompt or project name
        summary_or_prompt = project.project_summary or project.original_prompt or project.name
        
        # Add additional context if provided
        if additional_context:
            summary_or_prompt = f"{summary_or_prompt}\n\nAdditional Context: {additional_context}"
        
        if not summary_or_prompt:
            logging.warning(f"No project summary, prompt, or name available to generate domains for project {project_uid}")
            return []
        
        try:
            model_manager = ModelManager()
            domain_prompt = get_ai_domains_prompt(summary_or_prompt)
            ai_domains_raw, domains_metadata = model_manager.query_model_question(
                prompt=domain_prompt,
                model_type="openai"
            )
            
            # Parse domains
            ai_domains = ai_domains_raw.strip().split('\n') if ai_domains_raw else []
            logging.info(f"Generated {len(ai_domains)} domains for project {project_uid}")
            
            # Save domains to project synchronously (reliable and fast)
            if ai_domains:
                project.domains = ai_domains
                db_session = self.db if self.db else next(get_db())
                db_session.commit()
                logging.info(f"✅ Saved {len(ai_domains)} domains to project {project_uid}")
            
            return ai_domains
            
        except Exception as e:
            logging.error(f"Error generating domains for project {project_uid}: {e}")
            return []