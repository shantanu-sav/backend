import sys
print (sys.path)
from app.models import User, Workspace, Project
from app.models.database import SessionLocal
from app.api.v1.services.user_service import UserService
from app.api.v1.schemas.user import UserCreate
# from app.models.user impor


from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

def intialize_flow(user_data: Dict[str, Any], db: Optional[Session] = None) -> Dict[str, int]:
    """
    Creates a user, workspace, project, and establishes relations among them.
    :param user_data: dict with user details (e.g., {'name': ..., 'email': ...})
    :param db: Optional database session
    :return: dict with created objects' IDs
    based of user
    1) create user if not exists
    2) create a workspace for user.
    3) create a project for user.
    This is just called once when we have a new user or existing user to create a project.

    """
    # Create database session
    if db is None:
        db = SessionLocal()
    try:
        # Create User
        service = UserService(db)
        user_create = UserCreate(**user_data)
        user = service.create_user(user_create)
         # Get user.id

        # Create Workspace and relate to User
        import re
        import time
        unique_suffix = str(int(time.time()))
        workspace_name = f"{user.display_name}'s Workspace"
        workspace_slug = re.sub(r'[^a-zA-Z0-9]+', '-', workspace_name.lower()).strip('-')
        workspace_slug = f"{workspace_slug}-{unique_suffix}"  # Make it unique
        workspace = Workspace(
            name=workspace_name, 
            slug=workspace_slug,
            owner_id=user.id
        )
        db.add(workspace)
        db.flush()  # Get workspace.id

        # Create Project and relate to Workspace
        project_name = f"{user.display_name}'s Project"
        project_slug = re.sub(r'[^a-zA-Z0-9]+', '-', project_name.lower()).strip('-')
        project_slug = f"{project_slug}-{unique_suffix}"  # Make it unique
        project = Project(
            name=project_name,
            slug=project_slug,
            workspace_id=workspace.id,
            creator_id=user.id
        )
        db.add(project)
        db.flush()  # Get project.id

        # Optionally, relate user to project (if model supports)
        # project.users.append(user)  # If many-to-many

        db.commit()

        return {
            "user_id": user.id,
            "workspace_id": workspace.id,
            "project_id": project.project_uid
        }
    except Exception as e:
        print("Error occurred while creating user, workspace, and project:", e)
        db.rollback()
        raise e
    finally:
        db.close()

if __name__ == "__main__":
    print ("miiiinnnnnnn")
    import time
    unique_id = str(int(time.time()))
    test_user_data = {
                "display_name": "shahid1",
                "avatar_url": "string.com/shahid",
                "bio": "string",
                "vibe_role": "user",
                "vibe_permissions": {
                    "additionalProp1": {}
                },
                "parent_user_id": "123223",
                "parent_username": "shahid",
                "email": "shahidd2@sav.com",
                "parent_role": "string"
                }
    result = intialize_flow(test_user_data)
    print("Created IDs:", result)