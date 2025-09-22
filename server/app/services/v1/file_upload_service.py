from fastapi import HTTPException, UploadFile
from typing import List, Dict, Tuple
import os
from pathlib import Path
from datetime import datetime
import uuid
from sqlalchemy.orm import Session
import asyncio
import re
import aiofiles
import cloudinary
import cloudinary.uploader
from app.core.config import settings

from app.models.files_upload import FileUpload
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService


class FileUploadService:
    def __init__(self, db: Session):
        self.db = db
        self.static_dir = Path("app/static")
        self.static_dir.mkdir(exist_ok=True, parents=True)
        self.allowed_extensions = {".txt", ".pdf"}
        self.allowed_types = {"text/plain", "application/pdf"}
        self.max_file_size = 10 * 1024 * 1024  # 10MB
        self.max_files = 10
        self.invalid_filename_pattern = re.compile(r'[<>:"|?*\\/]')
        
        # Configure Cloudinary
        cloudinary.config(
            cloud_name=settings.cloudinary_cloud_name,
            api_key=settings.cloudinary_api_key,
            api_secret=settings.cloudinary_api_secret
        )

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

    async def upload_to_cloudinary(self, content: bytes, filename: str, project_uuid: str, content_type: str) -> str:
        """Upload file to Cloudinary and return the URL."""
        try:
            # Generate unique public_id
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            file_id = str(uuid.uuid4())[:8]
            public_id = f"vibe_files/{project_uuid}/{timestamp}_{file_id}_{filename}"
            
            # Determine resource type
            resource_type = "raw"  # For PDFs and other non-image files
            if content_type == "text/plain":
                resource_type = "raw"
            
            # Upload to Cloudinary
            upload_result = cloudinary.uploader.upload(
                content,
                public_id=public_id,
                resource_type=resource_type,
                folder=f"vibe_files/{project_uuid}",
                use_filename=True,
                unique_filename=False,
                overwrite=False
            )
            
            return upload_result.get('secure_url')
            
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to upload file '{filename}' to Cloudinary: {str(e)}"
            )

    async def upload_files_to_cloudinary_batch(self, file_operations: List[Tuple[bytes, str, str, str]]) -> List[str]:
        """Upload multiple files to Cloudinary concurrently."""
        async def upload_single_file(content: bytes, filename: str, project_uuid: str, content_type: str):
            return await self.upload_to_cloudinary(content, filename, project_uuid, content_type)
        
        # Execute all uploads concurrently
        upload_tasks = [
            upload_single_file(content, filename, project_uuid, content_type) 
            for content, filename, project_uuid, content_type in file_operations
        ]
        
        return await asyncio.gather(*upload_tasks)

    async def save_file_locally(self, content: bytes, project_uuid: str, filename: str) -> str:
        """Save file to local static directory and return the static path."""
        # Create directory structure: static/{project_uuid}/files/
        project_dir = self.static_dir / project_uuid / "files"
        project_dir.mkdir(parents=True, exist_ok=True)
        
        # Full file path
        file_path = project_dir / filename
        
        # Save file
        async with aiofiles.open(file_path, 'wb') as f:
            await f.write(content)
        
        # Return static path for serving
        return f"static/{project_uuid}/files/{filename}"

    async def save_files_locally_batch(self, file_operations: List[Tuple[bytes, str, str]]) -> List[str]:
        """Save multiple files locally concurrently."""
        async def save_single_file(content: bytes, project_uuid: str, filename: str):
            return await self.save_file_locally(content, project_uuid, filename)
        
        # Execute all file saves concurrently
        save_tasks = [
            save_single_file(content, project_uuid, filename) 
            for content, project_uuid, filename in file_operations
        ]
        
        return await asyncio.gather(*save_tasks)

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
        
        # Process text content if needed
        file_text = None
        if file.content_type == "text/plain":
            try:
                file_text = content.decode('utf-8')
                if not file_text.strip():
                    raise HTTPException(status_code=400, detail=f"Empty text file '{filename}'")
            except UnicodeDecodeError:
                file_text = content.decode('utf-8', errors='ignore')
        
        # Prepare database record data (URL will be set after Cloudinary upload)
        db_record_data = {
            "filename": new_filename,
            "original_filename": filename,
            "text": file_text,
            "permission": permission["public"],
            "file_path": "",  # Will be set to Cloudinary URL
            "url": ""  # Will be set to Cloudinary URL
        }
        
        # Reset file position for potential reuse
        await file.seek(0)
        
        return db_record_data, content, file.content_type

    async def upload_files_batch(self, files: List[UploadFile], permissions_dict: Dict, project_uuid: str, user_info: dict) -> Dict:
        """Optimized batch file upload with Cloudinary integration for public files and local storage for all files."""
        # Fast initial validation
        self.validate_batch_structure(files, permissions_dict)
        project_id = self.validate_project_access(project_uuid, user_info)
        
        # Generate timestamp once for all files
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Track filenames for duplicate detection
        filenames = set()
        cloudinary_operations = []  # Only for public files
        local_save_operations = []  # For all files
        db_records_data = []
        processed_files = []
        public_file_indices = []  # Track which files are public
        
        try:
            # Process all files sequentially for validation, prepare for batch operations
            for i, file in enumerate(files):
                # Validate permission for this file
                permission = self.validate_file_permission(file.filename, permissions_dict)
                
                db_record_data, content, content_type = await self.process_file_data(
                    file, permission, project_uuid, timestamp, filenames
                )
                
                # Add project_id to database record
                db_record_data["project_id"] = project_id
                
                # Prepare local file save for all files
                local_save_operations.append((content, project_uuid, db_record_data["filename"]))
                
                # Only prepare Cloudinary upload for public files
                if permission["public"]:
                    cloudinary_operations.append((content, file.filename, project_uuid, content_type))
                    public_file_indices.append(i)
                
                db_records_data.append(db_record_data)
                
                # Prepare response data template
                processed_files.append({
                    "original_name": file.filename,
                    "filename": db_record_data["filename"],
                    "size": len(content),
                    "content_type": content_type,
                    "public": db_record_data["permission"],
                    "project_uuid": project_uuid
                })
            
            # Execute batch operations
            # 1. Save all files locally concurrently
            local_paths = await self.save_files_locally_batch(local_save_operations)
            
            # 2. Upload only public files to Cloudinary concurrently
            cloudinary_urls = []
            if cloudinary_operations:
                cloudinary_urls = await self.upload_files_to_cloudinary_batch(cloudinary_operations)
            
            # 3. Update database records with paths and URLs
            for i, local_path in enumerate(local_paths):
                # Set local file path for all files
                db_records_data[i]["file_path"] = local_path
                
                # Set Cloudinary URL only for public files
                if i in public_file_indices and cloudinary_urls:
                    url_index = public_file_indices.index(i)
                    cloudinary_url = cloudinary_urls[url_index]
                    db_records_data[i]["url"] = cloudinary_url
                else:
                    # Private files don't get Cloudinary URL
                    db_records_data[i]["url"] = None
            
            # 4. Create all database records in single transaction
            file_records = self.create_file_records_batch(db_records_data)
            
            # 5. Build final response
            for i, file_record in enumerate(file_records):
                processed_files[i].update({
                    "id": file_record.id,
                    "uploaded_at": file_record.uploaded_at.isoformat(),
                    "created_at": file_record.created_at.isoformat()
                })
        
        except Exception as e:
            # Rollback database changes
            self.db.rollback()
            
            # Cleanup any locally saved files
            cleanup_tasks = []
            for i, (_, project_uuid, filename) in enumerate(local_save_operations):
                if i < len(local_paths):  # Only cleanup files that were actually saved
                    file_path = self.static_dir / project_uuid / "files" / filename
                    if file_path.exists():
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
            "project_uuid": project_uuid
        }