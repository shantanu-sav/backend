from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from typing import List, Optional, Dict
from app.core.security import verify_token
import os
import json
from pathlib import Path
import aiofiles
from datetime import datetime
import uuid
from app.models.files_upload import FileUpload
from app.models.database import get_db
from sqlalchemy.orm import Session
from fastapi import Depends
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService


router = APIRouter(prefix="/vibe", tags=["files"])

# Create static directory if it doesn't exist
STATIC_DIR = Path("app/static")
STATIC_DIR.mkdir(exist_ok=True, parents=True)

@router.post("/upload")
async def upload_files(
    files: List[UploadFile] = File(...),
    file_permissions: str = Form(...),
    project_uuid: str = Form(...),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token),
):
    """
    Upload multiple files with permission settings to static/project_uuid folder.
    
    Args:
        files: List of files to upload (txt or pdf only)
        file_permissions: JSON object mapping filename to permission 
                         {"filename1.txt": {"public": true}, "filename2.pdf": {"public": false}}
        project_uuid: Project ID to create folder structure
    
    Returns:
        Success response with uploaded file details
    """
    
    # Validate file count
    if len(files) > 10:
        raise HTTPException(status_code=400, detail="Maximum 10 files allowed")
    
    if not files:
        raise HTTPException(status_code=400, detail="No files uploaded")
    
    # Validate project_uuid
    if not project_uuid or not project_uuid.strip():
        raise HTTPException(status_code=400, detail="project_uuid is required")
    
    # Get user_id and project_id from project_uuid
    service = UserService(db)
    user_id = service.get_user_from_user_info(user_info).id
    project_service = ProjectService(db)
    project = project_service.get_project_by_uuid_and_user_id(project_uuid, user_id)
    
    if not project:
        raise HTTPException(status_code=404, detail="Project not found or access denied")
    
    project_id = project.id
    
    # Create project-specific upload directory
    upload_dir = STATIC_DIR / project_uuid
    upload_dir.mkdir(exist_ok=True, parents=True)
    
    # Parse file permissions
    try:
        permissions_dict = json.loads(file_permissions)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid file_permissions format. Expected JSON object.")
    
    if not isinstance(permissions_dict, dict):
        raise HTTPException(status_code=400, detail="file_permissions must be a JSON object")
    
    # Validate file types and permissions
    allowed_types = ["text/plain", "application/pdf"]
    allowed_extensions = [".txt", ".pdf"]
    
    uploaded_files = []
    
    try:
        for i, file in enumerate(files):
            # Check if permission exists for this filename
            if file.filename not in permissions_dict:
                raise HTTPException(
                    status_code=400,
                    detail=f"Permission not found for file: {file.filename}"
                )
            
            permission = permissions_dict[file.filename]
            
            # Validate file type
            if file.content_type not in allowed_types:
                raise HTTPException(
                    status_code=400, 
                    detail=f"File {file.filename}: Only .txt and .pdf files are allowed"
                )
            
            # Validate file extension
            file_extension = Path(file.filename).suffix.lower()
            if file_extension not in allowed_extensions:
                raise HTTPException(
                    status_code=400, 
                    detail=f"File {file.filename}: Only .txt and .pdf extensions are allowed"
                )
            
            # Validate permission object
            if not isinstance(permission, dict) or "public" not in permission:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid permission for file {file.filename}. Expected object with 'public' boolean property."
                )
            
            if not isinstance(permission.get("public"), bool):
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid permission for file {file.filename}. 'public' must be a boolean value."
                )
            
            # Validate file size (10MB limit)
            content = await file.read()
            if len(content) > 10 * 1024 * 1024:
                raise HTTPException(
                    status_code=400,
                    detail=f"File {file.filename}: File size exceeds 10MB limit"
                )
            
            # Generate unique filename
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            file_id = str(uuid.uuid4())[:8]
            file_extension = Path(file.filename).suffix
            new_filename = f"{timestamp}_{file_id}_{file.filename}"
            file_path = upload_dir / new_filename
            
            # Read file content for text files
            file_text = None
            if file.content_type == "text/plain":
                try:
                    file_text = content.decode('utf-8')
                except UnicodeDecodeError:
                    file_text = content.decode('utf-8', errors='ignore')
            
            # Save file
            async with aiofiles.open(file_path, 'wb') as f:
                await f.write(content)
            
            # Save to database
            file_record = FileUpload(
                project_id=project_id,  # Use actual project_id instead of project_uuid
                filename=new_filename,
                original_filename=file.filename,
                text=file_text,
                permission=permission["public"],
                file_path=str(file_path),
                url=f"/static/{project_uuid}/{new_filename}"
            )
            
            db.add(file_record)
            db.commit()
            db.refresh(file_record)
            
            # Add to uploaded files list
            uploaded_files.append({
                "id": file_record.id,
                "original_name": file.filename,
                "filename": new_filename,
                "path": str(file_path),
                "project_uuid": project_uuid,
                "size": len(content),
                "content_type": file.content_type,
                "public": permission["public"],
                "uploaded_at": file_record.uploaded_at.isoformat(),
                "created_at": file_record.created_at.isoformat()
            })
            
            # Reset file position for next iteration
            await file.seek(0)
    
    except Exception as e:
        # Clean up any uploaded files and database records if there's an error
        db.rollback()
        for uploaded_file in uploaded_files:
            try:
                os.unlink(uploaded_file["path"])
            except OSError:
                pass
        
        if isinstance(e, HTTPException):
            raise
        else:
            raise HTTPException(status_code=500, detail=f"File upload failed: {str(e)}")
    
    return {
        "success": True,
        "message": "Files uploaded successfully",
        "files": uploaded_files,
        "count": len(uploaded_files),
        "permissions": permissions_dict[file.filename],
        "project_uuid": project_uuid
    }
