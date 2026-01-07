"""
Knowledge service for CRUD operations and business logic
"""
import os
import json
import hashlib
from typing import Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func
from fastapi import HTTPException, UploadFile, Depends
from app.models.knowledge import KnowledgeItem, FileType
from app.api.v1.schemas.knowledge import (
    KnowledgeItemCreate, 
    KnowledgeItemUpdate, 
    KnowledgeItemFilter
)
from app.core.config import settings


class KnowledgeService:
    """Service class for knowledge operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def create_knowledge_item(
        self, 
        item_data: KnowledgeItemCreate, 
        creator_id: int,
        file_content: Optional[bytes] = None,
        file_path: Optional[str] = None
    ) -> KnowledgeItem:
        """Create a new knowledge item"""
        
        # Validate that either file_content or file_path is provided
        if not file_content and not file_path:
            raise HTTPException(
                status_code=400, 
                detail="Either file content or file path must be provided"
            )
        
        # Calculate file size
        file_size = len(file_content) if file_content else None
        if file_path and os.path.exists(file_path):
            file_size = os.path.getsize(file_path)
        
        # Determine file data and mime type
        file_data = file_content
        mime_type = item_data.file_name.split('.')[-1] if '.' in item_data.file_name else 'unknown'
        
        # For simple implementation, use workspace_id = 1 
        workspace_id = 1
        
        # Create the knowledge item
        db_item = KnowledgeItem(
            title=item_data.title,
            description=item_data.description,
            file_type=item_data.file_type,
            file_name=item_data.file_name,
            file_data=file_data,
            file_size=file_size,
            mime_type=mime_type,
            content=item_data.content or "",  # Provide empty string if None to satisfy NOT NULL constraint
            tags=json.dumps(item_data.tags) if item_data.tags else None,
            workspace_id=workspace_id,
            creator_id=creator_id,
            user_id=creator_id,  # Set both for compatibility
            is_public=item_data.is_public,
            # Set old fields for compatibility
            slug=item_data.title.lower().replace(" ", "-"),
            knowledge_type=item_data.file_type.value.upper(),
            status="active",
            access_level="private" if not item_data.is_public else "public"
        )
        
        self.db.add(db_item)
        self.db.commit()
        self.db.refresh(db_item)
        
        return db_item
    
    def get_knowledge_item(self, item_id: int, user_id: int) -> Optional[KnowledgeItem]:
        """Get a knowledge item by ID with access control"""
        item = self.db.query(KnowledgeItem).filter(KnowledgeItem.id == item_id).first()
        
        if not item:
            return None
        
        # Check access permissions
        if not item.is_public and item.creator_id != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        return item
    
    def get_knowledge_items(
        self, 
        user_id: int,
        workspace_id: Optional[int] = None,
        filters: Optional[KnowledgeItemFilter] = None,
        skip: int = 0, 
        limit: int = 100
    ) -> Tuple[List[KnowledgeItem], int]:
        """Get knowledge items with filtering and pagination"""
        
        query = self.db.query(KnowledgeItem)
        
        # Base access control: own items or public items
        query = query.filter(
            or_(
                KnowledgeItem.creator_id == user_id,
                KnowledgeItem.is_public == True
            )
        )
        
        # Filter by workspace if provided
        if workspace_id:
            query = query.filter(KnowledgeItem.workspace_id == workspace_id)
        
        # Apply filters if provided
        if filters:
            if filters.file_type:
                query = query.filter(KnowledgeItem.file_type == filters.file_type)
            
            if filters.is_public is not None:
                query = query.filter(KnowledgeItem.is_public == filters.is_public)
            
            if filters.creator_id:
                query = query.filter(KnowledgeItem.creator_id == filters.creator_id)
            
            if filters.tags:
                # Search for items that have any of the specified tags
                tag_conditions = []
                for tag in filters.tags:
                    tag_conditions.append(
                        func.json_extract(KnowledgeItem.tags, '$').like(f'%"{tag}"%')
                    )
                if tag_conditions:
                    query = query.filter(or_(*tag_conditions))
            
            if filters.search:
                # Search in title, description, and content
                search_term = f"%{filters.search}%"
                query = query.filter(
                    or_(
                        KnowledgeItem.title.ilike(search_term),
                        KnowledgeItem.description.ilike(search_term),
                        KnowledgeItem.content.ilike(search_term)
                    )
                )
        
        # Get total count before pagination
        total = query.count()
        
        # Apply pagination and order by created_at desc
        items = query.order_by(KnowledgeItem.created_at.desc()).offset(skip).limit(limit).all()
        
        return items, total
    
    def update_knowledge_item(
        self, 
        item_id: int, 
        item_data: KnowledgeItemUpdate, 
        user_id: int
    ) -> Optional[KnowledgeItem]:
        """Update a knowledge item"""
        
        item = self.db.query(KnowledgeItem).filter(KnowledgeItem.id == item_id).first()
        
        if not item:
            return None
        
        # Check ownership
        if item.creator_id != user_id:
            raise HTTPException(status_code=403, detail="You can only update your own items")
        
        # Update fields that are provided
        update_data = item_data.dict(exclude_unset=True)
        for field, value in update_data.items():
            setattr(item, field, value)
        
        self.db.commit()
        self.db.refresh(item)
        
        return item
    
    def delete_knowledge_item(self, item_id: int, user_id: int) -> bool:
        """Delete a knowledge item"""
        
        item = self.db.query(KnowledgeItem).filter(KnowledgeItem.id == item_id).first()
        
        if not item:
            return False
        
        # Check ownership
        if item.creator_id != user_id:
            raise HTTPException(status_code=403, detail="You can only delete your own items")
        
        # Delete associated file if it exists
        if item.file_path and os.path.exists(item.file_path):
            try:
                os.remove(item.file_path)
            except OSError:
                pass  # File might already be deleted
        
        self.db.delete(item)
        self.db.commit()
        
        return True
    
    def upload_file(
        self, 
        file: UploadFile, 
        item_data: KnowledgeItemCreate,
        creator_id: int,
        store_in_db: bool = None
    ) -> KnowledgeItem:
        """Upload a file and create a knowledge item"""
        
        # Read file content
        file_content = file.file.read()
        file_size = len(file_content)
        
        # Determine storage strategy
        if store_in_db is None:
            # Store in DB if file is smaller than 1MB, otherwise use filesystem
            store_in_db = file_size < 1024 * 1024  # 1MB
        
        file_path = None
        db_content = None
        
        if store_in_db:
            # Store content in database
            db_content = file_content
        else:
            # Store file in filesystem
            file_path = self._save_file_to_disk(file_content, item_data.file_name, creator_id)
        
        # Update item data with file information
        item_data.mime_type = file.content_type
        item_data.file_name = file.filename or item_data.file_name
        
        # Extract text content for search (basic implementation)
        content = self._extract_text_content(file_content, file.content_type)
        if content:
            item_data.content = content
        
        return self.create_knowledge_item(
            item_data=item_data,
            creator_id=creator_id,
            file_content=db_content,
            file_path=file_path
        )
    
    def _save_file_to_disk(self, file_content: bytes, filename: str, user_id: int) -> str:
        """Save file to disk and return the path"""
        
        # Create uploads directory if it doesn't exist
        upload_dir = os.path.join(settings.data_dir, "uploads", str(user_id))
        os.makedirs(upload_dir, exist_ok=True)
        
        # Generate unique filename using hash
        file_hash = hashlib.md5(file_content).hexdigest()
        file_extension = os.path.splitext(filename)[1]
        unique_filename = f"{file_hash}{file_extension}"
        
        file_path = os.path.join(upload_dir, unique_filename)
        
        # Write file to disk
        with open(file_path, "wb") as f:
            f.write(file_content)
        
        return file_path
    
    def _extract_text_content(self, file_content: bytes, content_type: str) -> Optional[str]:
        """Extract text content from file for search purposes"""
        
        if content_type and content_type.startswith('text/'):
            try:
                return file_content.decode('utf-8')
            except UnicodeDecodeError:
                return None
        
        # For other file types, we could add more sophisticated extraction
        # using libraries like PyPDF2, python-docx, etc.
        # For now, return None for non-text files
        return None


from app.core.config import settings
