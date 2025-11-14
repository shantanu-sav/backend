"""
ContextHistory model for storing context data as key-value pairs.
"""

from sqlalchemy import Column, Integer, JSON, DateTime, func, ForeignKey
from sqlalchemy.orm import relationship
from .base import Base


class ContextHistory(Base):
    __tablename__ = 'context_history'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey('projects.id'), nullable=False)
    workspace_id = Column(Integer, ForeignKey('workspaces.id'), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    context = Column(JSON, nullable=False)  # Key-value pairs of chat data
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())
    
    # Relationships
    jobs = relationship("Job", back_populates="context_history")
    
    def __repr__(self):
        return f"<ContextHistory(id={self.id}, user_id={self.user_id}, project_id={self.project_id})>"
