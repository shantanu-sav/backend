"""
Third-party data model for storing third-party integration information
"""
from sqlalchemy import Column, Integer, String, DateTime, JSON, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from .base import Base


class ThirdPartyData(Base):
    """
    Model for storing third-party service integration data
    Linked to projects via project_uid
    """
    __tablename__ = "third_party_data"
    
    id = Column(Integer, primary_key=True, index=True)
    project_uid = Column(
        String(6), 
        ForeignKey('projects.project_uid', ondelete='CASCADE'), 
        nullable=False,
        index=True
    )
    service_name = Column(String(255), nullable=False, index=True)
    env_variables = Column(JSON, nullable=True)
    deployment_target = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationship to Project model
    project = relationship("Project", backref="third_party_data")
    
    def __repr__(self):
        return f"<ThirdPartyData(id={self.id}, project_uid={self.project_uid}, service_name={self.service_name})>"
