from sqlalchemy import Column, String, Text, Boolean, DateTime, Integer, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid
from .base import Base

class FileUpload(Base):
    __tablename__ = "files_uploads"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(Integer, ForeignKey('projects.id'), nullable=False)
    filename = Column(String(255), nullable=False)
    original_filename = Column(String(255), nullable=False)
    text = Column(Text, nullable=True)  # File content if text file
    permission = Column(Boolean, nullable=False, default=False)  # True for public, False for private
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    file_path = Column(String(500), nullable=False)
    url = Column(String(500), nullable=True)  # URL to access the file if needed

    project = relationship("Project", back_populates="files_uploads")

    def __repr__(self):
        return f"<FileUpload(id={self.id}, project_id={self.project_id}, filename={self.filename})>"

    def to_dict(self):
        return {
            "id": self.id,
            "project_id": self.project_id,  # Return actual project_id stored in DB
            "filename": self.filename,
            "original_filename": self.original_filename,
            "text": self.text,
            "permission": self.permission,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
            "file_path": self.file_path,
            "url": self.url
        }

    @classmethod
    def get_files_by_project_id(cls, db, project_id):
        """
        Retrieve all file records for a given project_id
        
        Args:
            db: Database session
            project_id: The project ID to get files for
            
        Returns:
            List of FileUpload objects
        """
        return db.query(cls).filter(cls.project_id == project_id).all()

    @classmethod
    def get_files_by_project_and_file_ids(cls, db, project_id, file_ids):
        """
        Retrieve specific file records by project_id and list of file_ids
        
        Args:
            db: Database session
            project_id: The project ID to get files for
            file_ids: List of file IDs to retrieve (can be single ID or multiple IDs)
            
        Returns:
            List of FileUpload objects matching the criteria
        """
        if isinstance(file_ids, str):
            file_ids = [file_ids]  # Convert single ID to list
        
        return db.query(cls).filter(
            cls.project_id == project_id,
            cls.id.in_(file_ids)
        ).all()

    @classmethod
    def get_file_by_project_and_file_id(cls, db, project_id, file_id):
        """
        Retrieve a single file record by project_id and file_id
        
        Args:
            db: Database session
            project_id: The project ID
            file_id: The specific file ID
            
        Returns:
            FileUpload object or None if not found
        """
        return db.query(cls).filter(
            cls.project_id == project_id,
            cls.id == file_id
        ).first()
