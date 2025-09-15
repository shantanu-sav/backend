"""
Simple knowledge store for documents and images
"""
from sqlalchemy import Column, Integer, String, DateTime, Boolean, Text, ForeignKey, Enum as SQLEnum, JSON, LargeBinary
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from enum import Enum
from .base import Base


class FileType(str, Enum):
    """Types of files that can be stored"""
    DOCUMENT = "document"      # PDF, DOC, TXT, MD
    IMAGE = "image"           # JPG, PNG, GIF, SVG
    OTHER = "other"           # Any other file type


class KnowledgeItem(Base):
    """Simple knowledge store for documents and images"""
    __tablename__ = "knowledge_items"

    id = Column(Integer, primary_key=True, index=True)
    
    # Basic information
    title = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    
    # File information
    file_type = Column(SQLEnum(FileType), nullable=False, index=True)
    file_name = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=True)  # For file system storage
    file_data = Column(LargeBinary, nullable=True)  # For database storage (small files)
    file_size = Column(Integer, nullable=True)  # Size in bytes
    mime_type = Column(String(100), nullable=True)  # e.g., image/jpeg, application/pdf
    
    # Content
    content = Column(Text, nullable=True)  # Changed to nullable to match DB
    
    # Tags for organization
    tags = Column(JSON, nullable=True)  # Simple list of tags: ["tag1", "tag2"]
    
    # Ownership and access
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True)  # Changed to nullable to match DB
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)  # Added to match existing DB
    is_public = Column(Boolean, default=False, nullable=False)  # Simple public/private
    
    # Old fields that exist in the database but we'll ignore in the API
    slug = Column(String(255), nullable=True)
    summary = Column(Text, nullable=True)
    knowledge_type = Column(String(14), nullable=True)
    status = Column(String(10), nullable=True)
    access_level = Column(String(9), nullable=True)
    content_metadata = Column(JSON, nullable=True)
    category_id = Column(Integer, nullable=True)  # Removed foreign key constraint
    view_count = Column(Integer, nullable=True, default=0)
    usage_count = Column(Integer, nullable=True, default=0)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    workspace = relationship("Workspace", back_populates="knowledge_items")
    creator = relationship("User", back_populates="knowledge_items", foreign_keys=[creator_id])
    
    def __repr__(self):
        return f"<KnowledgeItem(id={self.id}, title='{self.title}', type='{self.file_type}')>"
