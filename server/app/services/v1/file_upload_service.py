from fastapi import HTTPException, UploadFile
from typing import List, Dict, Tuple
import os
from pathlib import Path
import aiofiles
from datetime import datetime
import uuid
from sqlalchemy.orm import Session
import asyncio
import re

from app.models.files_upload import FileUpload
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService


class FileUploadService:
    def __init__(self, db: Session):
        self.db = db
        self.static_dir = Path("app/static")
        self.static_dir.mkdir(exist_ok=True, parents=True)
        self.allowed_extensions = {".txt", ".pdf"}  # Use set for O(1) lookup
        self.allowed_types = {"text/plain", "application/pdf"}
        self.max_file_size = 10 * 1024 * 1024  # 10MB
        self.max_files = 10
        # Pre-compile regex for filename validation
        self.invalid_filename_pattern = re.compile(r'[<>:"|?*\\/]')

    def validate_project_access(self, project_uuid: str, user_info: dict) -> int:
        """Validate project access and return project_id."""
        if not project_uuid or not project_uuid.strip():
            raise HTTPException(status_code=400, detail="project_uuid is required")
        
        user_service = UserService(self.db)
        user_id = user_service.get_user_from_user_info(user_info).id
        project_service = ProjectService(self.db)
        project = project_service.get_project_by_uuid_and_user_id(project_uuid, user_id)
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found or access denied")
        
        return project.id

    async def save_files_batch(self, file_operations: List[Tuple[bytes, str]]) -> None:
        """Save multiple files concurrently."""
        async def save_single_file(content: bytes, file_path: str):
            async with aiofiles.open(file_path, 'wb') as f:
                await f.write(content)
        
        # Execute all file writes concurrently
        await asyncio.gather(*[
            save_single_file(content, path) for content, path in file_operations
        ])

    def create_file_records_batch(self, file_records_data: List[Dict]) -> List[FileUpload]:
        """Create multiple database records in a single transaction."""
        file_records = []
        for data in file_records_data:
            file_record = FileUpload(**data)
            file_records.append(file_record)
            self.db.add(file_record)
        
        # Single commit for all records
        self.db.commit()
        
        # Refresh all records
        for record in file_records:
            self.db.refresh(record)
        
        return file_records

    def validate_batch_structure(self, files: List[UploadFile], permissions_dict: Dict) -> None:
        """Fast batch validation of structure."""
        if len(files) > self.max_files:
            raise HTTPException(status_code=400, detail=f"Maximum {self.max_files} files allowed")
        
        if not files:
            raise HTTPException(status_code=400, detail="No files provided")

    def validate_filename_fast(self, filename: str) -> None:
        """Optimized filename validation."""
        if not filename or len(filename.strip()) == 0:
            raise HTTPException(status_code=400, detail="Filename cannot be empty")
        
        if len(filename) > 255:
            raise HTTPException(status_code=400, detail=f"Filename too long (max 255 chars)")
        
        if self.invalid_filename_pattern.search(filename):
            raise HTTPException(status_code=400, detail=f"Invalid characters in filename")

    def validate_file_permission(self, filename: str, permissions_dict: Dict) -> Dict:
        """Validate file permission exists and is properly formatted."""
        if filename not in permissions_dict:
            raise HTTPException(status_code=400, detail=f"Permission not found for file: {filename}")
        
        permission = permissions_dict[filename]
        
        if not isinstance(permission, dict) or "public" not in permission:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid permission for '{filename}'. Expected object with 'public' boolean property."
            )
        
        if not isinstance(permission.get("public"), bool):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid permission for '{filename}'. 'public' must be a boolean value."
            )
        
        return permission

    async def process_file_data(self, file: UploadFile, permission: Dict, project_uuid: str, timestamp: str, filenames: set) -> Tuple[Dict, bytes, str]:
        """Fast processing of individual file data."""
        filename = file.filename
        
        # Fast validations
        self.validate_filename_fast(filename)
        
        # Check duplicates
        if filename in filenames:
            raise HTTPException(status_code=400, detail=f"Duplicate filename: '{filename}'")
        filenames.add(filename)
        
        # Validate file type
        if file.content_type not in self.allowed_types:
            raise HTTPException(
                status_code=400, 
                detail=f"File {filename}: Only .txt and .pdf files are allowed"
            )
        
        # Check extension
        file_extension = Path(filename).suffix.lower()
        if file_extension not in self.allowed_extensions:
            raise HTTPException(status_code=400, detail=f"Invalid extension for '{filename}'")
        
        # Read and validate file content
        content = await file.read()
        if len(content) > self.max_file_size:
            raise HTTPException(status_code=400, detail=f"File '{filename}' exceeds 10MB limit")
        
        if len(content) == 0:
            raise HTTPException(status_code=400, detail=f"File '{filename}' is empty")
        
        # Generate unique filename
        file_id = str(uuid.uuid4())[:8]
        new_filename = f"{timestamp}_{file_id}_{filename}"
        
        # Create file path
        upload_dir = self.static_dir / project_uuid
        file_path = upload_dir / new_filename
        
        # Process text content if needed
        file_text = None
        if file.content_type == "text/plain":
            try:
                file_text = content.decode('utf-8')
                if not file_text.strip():
                    raise HTTPException(status_code=400, detail=f"Empty text file '{filename}'")
            except UnicodeDecodeError:
                file_text = content.decode('utf-8', errors='ignore')
        
        # Prepare database record data
        db_record_data = {
            "filename": new_filename,
            "original_filename": filename,
            "text": file_text,
            "permission": permission["public"],
            "file_path": str(file_path),
            "url": f"/static/{project_uuid}/{new_filename}"
        }
        
        # Reset file position for potential reuse
        await file.seek(0)
        
        return db_record_data, content, str(file_path)

    async def upload_files_batch(self, files: List[UploadFile], permissions_dict: Dict, project_uuid: str, user_info: dict) -> Dict:
        """Optimized batch file upload with concurrent processing."""
        # Fast initial validation
        self.validate_batch_structure(files, permissions_dict)
        project_id = self.validate_project_access(project_uuid, user_info)  # Convert project_uuid to project_id
        
        # Pre-create upload directory
        upload_dir = self.static_dir / project_uuid
        upload_dir.mkdir(exist_ok=True, parents=True)
        
        # Generate timestamp once for all files
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Track filenames for duplicate detection
        filenames = set()
        file_operations = []
        db_records_data = []
        processed_files = []
        
        try:
            # Process all files sequentially for validation, prepare for batch operations
            for file in files:
                # Validate permission for this file
                permission = self.validate_file_permission(file.filename, permissions_dict)
                
                db_record_data, content, file_path = await self.process_file_data(
                    file, permission, project_uuid, timestamp, filenames
                )
                
                # Add project_id to database record (converted from project_uuid)
                db_record_data["project_id"] = project_id
                
                # Prepare batch operations
                file_operations.append((content, file_path))
                db_records_data.append(db_record_data)
                
                # Prepare response data (return project_uuid for UI)
                processed_files.append({
                    "original_name": file.filename,
                    "filename": db_record_data["filename"],
                    "path": file_path,
                    "size": len(content),
                    "content_type": file.content_type,
                    "public": db_record_data["permission"],
                    "project_uuid": project_uuid  # Return project_uuid in response
                })
            
            # Execute batch operations
            # 1. Save all files concurrently
            await self.save_files_batch(file_operations)
            
            # 2. Create all database records in single transaction (stores project_id)
            file_records = self.create_file_records_batch(db_records_data)
            
            # 3. Build final response (include project_uuid for UI)
            for i, file_record in enumerate(file_records):
                processed_files[i].update({
                    "id": file_record.id,
                    "uploaded_at": file_record.uploaded_at.isoformat(),
                    "created_at": file_record.created_at.isoformat()
                })
        
        except Exception as e:
            # Fast cleanup - rollback DB and remove any created files
            self.db.rollback()
            
            # Cleanup files that might have been created
            cleanup_tasks = []
            for _, file_path in file_operations:
                if os.path.exists(file_path):
                    cleanup_tasks.append(asyncio.create_task(asyncio.to_thread(os.unlink, file_path)))
            
            if cleanup_tasks:
                await asyncio.gather(*cleanup_tasks, return_exceptions=True)
            
            if isinstance(e, HTTPException):
                raise
            else:
                raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")
        
        return {
            "success": True,
            "message": "Files uploaded successfully",
            "files": processed_files,
            "count": len(processed_files),
            "project_uuid": project_uuid  # Return project_uuid in main response
        }