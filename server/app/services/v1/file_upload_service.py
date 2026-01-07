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
import io
import PyPDF2


from app.models.files_upload import FileUpload
from app.services.v1.user_service import UserService
from app.services.v1.project_service import ProjectService


class FileUploadService:
    def __init__(self, db: Session):
        self.db = db
        from app.core.constants import STATIC_FILES_PATH
        self.static_dir = STATIC_FILES_PATH
        self.static_dir.mkdir(exist_ok=True, parents=True)
        self.allowed_extensions = {".txt", ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}
        self.allowed_types = {"text/plain", "application/pdf", "image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp", "image/bmp", "image/svg+xml"}
        self.max_file_size = 5 * 1024 * 1024  # 5MB
        self.max_files = 5
        self.invalid_filename_pattern = re.compile(r'[<>:"|?*\\/]')
        
        # Configure Cloudinary
        cloudinary.config(
            cloud_name=settings.cloudinary_cloud_name,
            api_key=settings.cloudinary_api_key,
            api_secret=settings.cloudinary_api_secret
        )

    def extract_pdf_text(self, content: bytes) -> str:
        """Extract text from PDF content cleanly."""        
        try:
            pdf_stream = io.BytesIO(content)
            pdf_reader = PyPDF2.PdfReader(pdf_stream)
            
            text_content = ""
            for page in pdf_reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text_content += page_text + "\n"
            
            # Clean up the extracted text
            cleaned_text = text_content.strip()
            
            # If no text was extracted, return empty string
            if not cleaned_text:
                return ""
            
            return cleaned_text
            
        except Exception as e:
            # If PDF text extraction fails, return empty string instead of failing
            return ""

    def validate_project_access(self, project_uid: str, user_info: dict) -> int:
        """Validate project access and return project_id."""
        if not project_uid or not project_uid.strip():
            raise HTTPException(status_code=400, detail="project_uid is required")

        user_service = UserService(self.db)
        user_id = user_service.get_user_from_user_info(user_info).id
        project_service = ProjectService(self.db)
        project = project_service.get_project_by_uuid_and_user_id(project_uid, user_id)

        if not project:
            raise HTTPException(status_code=404, detail="Project not found or access denied")
        
        return project.id

    async def upload_to_cloudinary(self, content: bytes, filename: str, project_uid: str, content_type: str) -> str:
        """Upload file to Cloudinary and return the URL."""
        try:
            # Clean public_id without file extension for raw files
            file_name_without_ext = filename.rsplit('.', 1)[0] if '.' in filename else filename
            public_id = f"vibe/{project_uid}/{file_name_without_ext}"
            
            # Base upload parameters
            upload_params = {
                "public_id": public_id,
                "overwrite": True,
                "use_filename": True,
                "unique_filename": False
            }
            
            # Handle different file types with proper resource_type
            if content_type.startswith("image/"):
                upload_params["resource_type"] = "image"
            elif content_type == "application/pdf":
                upload_params["resource_type"] = "raw"
                upload_params["format"] = "pdf"
                # Don't use attachment flag as it forces download instead of inline view
            elif content_type == "text/plain":
                upload_params["resource_type"] = "raw"
                upload_params["format"] = "txt"
            else:
                upload_params["resource_type"] = "raw"
            
            # Upload to Cloudinary
            upload_result = cloudinary.uploader.upload(content, **upload_params)
            
            # For raw files, construct the proper URL format
            if upload_params["resource_type"] == "raw":
                # Raw files need specific URL format: /raw/upload/v{version}/{public_id}.{format}
                version = upload_result.get('version')
                format_ext = upload_params.get('format', 'pdf')
                raw_url = f"https://res.cloudinary.com/{cloudinary.config().cloud_name}/raw/upload/v{version}/{public_id}.{format_ext}"
                return raw_url
            
            return upload_result.get('secure_url')
            
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to upload file '{filename}' to Cloudinary: {str(e)}"
            )

    async def upload_files_to_cloudinary_batch(self, file_operations: List[Tuple[bytes, str, str, str]]) -> List[str]:
        """Upload multiple files to Cloudinary concurrently."""
        async def upload_single_file(content: bytes, filename: str, project_uid: str, content_type: str):
            return await self.upload_to_cloudinary(content, filename, project_uid, content_type)
        
        # Execute all uploads concurrently
        upload_tasks = [
            upload_single_file(content, filename, project_uid, content_type) 
            for content, filename, project_uid, content_type in file_operations
        ]
        
        return await asyncio.gather(*upload_tasks)

    async def save_file_locally(self, content: bytes, project_uid: str, filename: str, is_public: bool = False) -> str:
        """Save file to local static directory and return the static path."""
        if not is_public:
            # For private files (permission: false), save to files/private folder
            project_dir = self.static_dir / project_uid / "files" / "private"
            project_dir.mkdir(parents=True, exist_ok=True)
            
            # Full file path
            file_path = project_dir / filename
            
            # Save file
            async with aiofiles.open(file_path, 'wb') as f:
                await f.write(content)
            
            # Return files/private path for private files
            return f"static/{project_uid}/files/private/{filename}"
        else:
            # For public files (permission: true), save to client/public folder
            project_dir = self.static_dir / project_uid / "client" / "public"
            project_dir.mkdir(parents=True, exist_ok=True)
            
            # Full file path
            file_path = project_dir / filename
            
            # Save file
            async with aiofiles.open(file_path, 'wb') as f:
                await f.write(content)
            
            # Return client/public path for public files
            return f"static/{project_uid}/client/public/{filename}"

    async def save_files_locally_batch(self, file_operations: List[Tuple[bytes, str, str, bool]]) -> List[str]:
        """Save multiple files locally concurrently."""
        async def save_single_file(content: bytes, project_uid: str, original_filename: str, is_public: bool):
            return await self.save_file_locally(content, project_uid, original_filename, is_public)

        # Execute all file saves concurrently
        save_tasks = [
            save_single_file(content, project_uid, original_filename, is_public)
            for content, project_uid, original_filename, is_public in file_operations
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

    async def process_file_data(self, file: UploadFile, permission: Dict, project_uid: str, timestamp: str, filenames: set) -> Tuple[Dict, bytes, str]:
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
                detail=f"File {filename}: Only .txt, .pdf, and image files (.jpg, .jpeg, .png, .gif, .webp, .bmp, .svg) are allowed"
            )
        
        # Check extension
        file_extension = Path(filename).suffix.lower()
        if file_extension not in self.allowed_extensions:
            raise HTTPException(status_code=400, detail=f"Invalid extension for '{filename}'")
        
        # Read and validate file content
        content = await file.read()
        if len(content) > self.max_file_size:
            raise HTTPException(status_code=400, detail=f"File '{filename}' exceeds 5MB limit")
        
        if len(content) == 0:
            raise HTTPException(status_code=400, detail=f"File '{filename}' is empty")
        
        # Generate unique filename
        file_id = str(uuid.uuid4())[:8]
        new_filename = f"{timestamp}_{file_id}_{filename}"
        
        # Process text content based on file type
        file_text = None
        if file.content_type == "text/plain":
            try:
                file_text = content.decode('utf-8')
                if not file_text.strip():
                    raise HTTPException(status_code=400, detail=f"Empty text file '{filename}'")
            except UnicodeDecodeError:
                file_text = content.decode('utf-8', errors='ignore')
        elif file.content_type == "application/pdf":
            # Extract text from PDF
            file_text = self.extract_pdf_text(content)
            # Note: We don't raise an error if PDF text extraction returns empty string
            # as some PDFs might be image-based or encrypted
        elif file.content_type.startswith("image/"):
            # Skip text extraction for images
            file_text = None
        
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

    async def upload_files_batch(self, files: List[UploadFile], permissions_dict: Dict, project_uid: str, user_info: dict) -> Dict:
        """Optimized batch file upload with Cloudinary integration for public files and local storage for all files."""
        # Fast initial validation
        self.validate_batch_structure(files, permissions_dict)
        project_id = self.validate_project_access(project_uid, user_info)
        
        # Generate timestamp once for all files
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Track filenames for duplicate detection
        filenames = set()
        cloudinary_operations = []  # Only for public files
        local_save_operations = []  # For private files only
        db_records_data = []
        processed_files = []
        public_file_indices = []  # Track which files are public
        private_file_indices = []  # Track which files are private
        
        try:
            # Process all files sequentially for validation, prepare for batch operations
            for i, file in enumerate(files):
                # Validate permission for this file
                permission = self.validate_file_permission(file.filename, permissions_dict)
                
                db_record_data, content, content_type = await self.process_file_data(
                    file, permission, project_uid, timestamp, filenames
                )
                
                # Add project_id to database record
                db_record_data["project_id"] = project_id
                
                # Handle file storage based on permission and file type
                if permission["public"]:
                    # For public files: Images go to Cloudinary, PDFs/text files go to client/public
                    if content_type.startswith("image/"):
                        # Images: Use Cloudinary
                        cloudinary_operations.append((content, file.filename, project_uid, content_type))
                        public_file_indices.append(i)
                    else:
                        # PDFs and text files: Save locally to client/public folder
                        local_save_operations.append((content, project_uid, file.filename, permission["public"]))
                        private_file_indices.append(i)
                else:
                    # Private files: Save locally to files/private folder
                    local_save_operations.append((content, project_uid, file.filename, permission["public"]))
                    private_file_indices.append(i)
                
                db_records_data.append(db_record_data)
                
                # Prepare response data template
                processed_files.append({
                    "original_name": file.filename,
                    "filename": db_record_data["filename"],
                    "size": len(content),
                    "content_type": content_type,
                    "public": db_record_data["permission"],
                    "project_uid": project_uid
                })
            
            # Execute batch operations
            # 1. Save private files locally concurrently
            local_paths = []
            if local_save_operations:
                local_paths = await self.save_files_locally_batch(local_save_operations)
            
            # 2. Upload public files to Cloudinary concurrently
            cloudinary_urls = []
            if cloudinary_operations:
                cloudinary_urls = await self.upload_files_to_cloudinary_batch(cloudinary_operations)
            
            # 3. Update database records with paths and URLs
            local_path_index = 0
            cloudinary_url_index = 0
            
            for i in range(len(db_records_data)):
                if i in private_file_indices:
                    # Check if this is a public PDF/text file or truly private file
                    is_public_non_image = db_records_data[i]["permission"] and not processed_files[i]["content_type"].startswith("image/")
                    
                    if is_public_non_image:
                        # Public PDFs/text files: Set local path for LLM access
                        db_records_data[i]["file_path"] = local_paths[local_path_index]
                        db_records_data[i]["url"] = local_paths[local_path_index]  # LLM can access this path
                    else:
                        # Private files: Set local path, no public URL
                        db_records_data[i]["file_path"] = local_paths[local_path_index]
                        db_records_data[i]["url"] = None  # No public URL for private files
                    
                    local_path_index += 1
                elif i in public_file_indices:
                    # Public images: Set Cloudinary URL
                    db_records_data[i]["url"] = cloudinary_urls[cloudinary_url_index]
                    db_records_data[i]["file_path"] = cloudinary_urls[cloudinary_url_index]  # Use Cloudinary URL as file path
                    cloudinary_url_index += 1
            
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
            for i, (_, project_uid_op, original_filename, is_public) in enumerate(local_save_operations):
                if i < len(local_paths):  # Only cleanup files that were actually saved
                    if not is_public:
                        # Private files are in client/public folder
                        file_path = self.static_dir / project_uid_op / "client" / "public" / original_filename
                    else:
                        # Public files backup are in files folder  
                        file_path = self.static_dir / project_uid_op / "files" / original_filename
                    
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
            "project_uid": project_uid
        }