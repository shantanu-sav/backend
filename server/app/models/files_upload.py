from sqlalchemy import Column, String, Text, Boolean, DateTime, Integer, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

Base = declarative_base()

class FileUpload(Base):
    __tablename__ = "files_uploads"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_uid = Column(Integer, ForeignKey('projects.id'), nullable=False)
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
