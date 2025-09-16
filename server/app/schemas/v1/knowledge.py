"""
Pydantic schemas for knowledge CRUD operations
"""
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from app.models.knowledge import FileType


class KnowledgeItemBase(BaseModel):
    """Base schema for knowledge items"""
    title: str = Field(..., min_length=1, max_length=255, description="Title of the knowledge item")
    description: Optional[str] = Field(None, description="Optional description")
    file_type: FileType = Field(..., description="Type of file (document, image, other)")
    file_name: str = Field(..., min_length=1, max_length=255, description="Original filename")
    mime_type: Optional[str] = Field(None, max_length=100, description="MIME type of the file")
    content: Optional[str] = Field(None, description="Extracted text content for search")
    tags: Optional[List[str]] = Field(default_factory=list, description="List of tags for organization")
    is_public: bool = Field(False, description="Whether the item is publicly accessible")

    @validator('tags', pre=True)
    def validate_tags(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            # If it's a string, split by comma
            return [tag.strip() for tag in v.split(',') if tag.strip()]
        if isinstance(v, list):
            return [str(tag).strip() for tag in v if str(tag).strip()]
        return []

    @validator('file_type', pre=True)
    def validate_file_type(cls, v):
        if isinstance(v, str):
            return FileType(v.lower())
        return v


class KnowledgeItemCreate(KnowledgeItemBase):
    """Schema for creating knowledge items"""
    workspace_id: int = Field(..., description="ID of the workspace this item belongs to")
    
    class Config:
        extra = "forbid"


class KnowledgeItemUpdate(BaseModel):
    """Schema for updating knowledge items"""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None)
    content: Optional[str] = Field(None)
    tags: Optional[List[str]] = Field(None)
    is_public: Optional[bool] = Field(None)

    @validator('tags', pre=True)
    def validate_tags(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            return [tag.strip() for tag in v.split(',') if tag.strip()]
        if isinstance(v, list):
            return [str(tag).strip() for tag in v if str(tag).strip()]
        return v

    class Config:
        extra = "forbid"


class KnowledgeItemResponse(KnowledgeItemBase):
    """Schema for knowledge item responses"""
    id: int
    workspace_id: int
    creator_id: int
    file_path: Optional[str] = None
    file_size: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class KnowledgeItemListResponse(BaseModel):
    """Schema for paginated knowledge item lists"""
    items: List[KnowledgeItemResponse]
    total: int
    page: int
    size: int
    pages: int

    class Config:
        from_attributes = True


class FileUploadResponse(BaseModel):
    """Schema for file upload responses"""
    message: str
    filename: str
    file_size: int
    knowledge_item_id: int

    class Config:
        from_attributes = True


class KnowledgeItemFilter(BaseModel):
    """Schema for filtering knowledge items"""
    file_type: Optional[FileType] = Field(None, description="Filter by file type")
    tags: Optional[List[str]] = Field(None, description="Filter by tags (any match)")
    is_public: Optional[bool] = Field(None, description="Filter by public/private status")
    search: Optional[str] = Field(None, description="Search in title, description, and content")
    creator_id: Optional[int] = Field(None, description="Filter by creator")

    @validator('tags', pre=True)
    def validate_tags(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            return [tag.strip() for tag in v.split(',') if tag.strip()]
        if isinstance(v, list):
            return [str(tag).strip() for tag in v if str(tag).strip()]
        return v

    class Config:
        extra = "forbid"
