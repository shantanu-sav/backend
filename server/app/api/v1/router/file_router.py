from fastapi import APIRouter, HTTPException, Response, UploadFile, File, Form
from typing import List
from app.core.security import verify_token
from pathlib import Path
from app.models.database import get_db
from sqlalchemy.orm import Session
from fastapi import Depends
from app.services.v1.file_upload_service import FileUploadService
import json

router = APIRouter(prefix="/vibe", tags=["files"])

# Create static directory if it doesn't exist
STATIC_DIR = Path("app/static")
STATIC_DIR.mkdir(exist_ok=True, parents=True)

@router.post("/upload-batch")
async def upload_files_batch(
    files: List[UploadFile] = File(...),
    file_permissions: str = Form(...),  # JSON string with permissions for each file
    project_uid: str = Form(...),
    db: Session = Depends(get_db),
    user_info: dict = Depends(verify_token)
):
    """
    Upload multiple files with permissions - Optimized for speed.
    
    Supported formats:
    - Text files: .txt (with text extraction)
    - PDF files: .pdf (with text extraction, max 5MB)
    - Image files: .jpg, .jpeg, .png, .gif, .webp, .bmp, .svg (no text extraction)
    
    Form Data:
    - files: Multiple file objects
    - file_permissions: JSON string mapping filename to permission
      '{"file1.txt": {"public": true}, "image.jpg": {"public": false}}'
    - project_uid: Project identifier
    """
    
    # Parse file permissions
    try:
        permissions_dict = json.loads(file_permissions)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid file_permissions format. Expected JSON object.")
    
    if not isinstance(permissions_dict, dict):
        raise HTTPException(status_code=400, detail="file_permissions must be a JSON object")
    
    file_service = FileUploadService(db)
    return await file_service.upload_files_batch(files, permissions_dict, project_uid, user_info)