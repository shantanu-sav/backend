"""
Supabase Project Pool model for managing pre-created Supabase projects
"""
from sqlalchemy import Column, Integer, String, DateTime, JSON, Index
from sqlalchemy.sql import func
from .base import Base


class SupabaseProjectPool(Base):
    """
    Supabase Project Pool model for managing and allocating Supabase projects
    
    This table maintains a pool of pre-created Supabase projects that can be
    allocated to backend projects on demand. Each Supabase project can only
    be assigned to one backend project (one-to-one mapping).
    """
    __tablename__ = "supabase_projects_pool"

    # Primary key
    id = Column(Integer, primary_key=True, index=True)
    
    # Supabase project identification (JSON)
    # Format: {"development": "<dev_project_id>", "main": "<main_project_id>"}
    supabase_project_id = Column(JSON, nullable=False)
    supabase_project_name = Column(String(255), nullable=False)
    
    # API Keys (JSON)
    # Format: {"development": "<dev_api_key>", "main": "<main_api_key>"}
    api_keys = Column(JSON, nullable=False)
    
    # JWT Secrets (JSON)
    # Format: {"development": "<dev_jwt_secret>", "main": "<main_jwt_secret>"}
    jwt_secrets = Column(JSON, nullable=False)
    
    # Connection configuration (JSON)
    # Format: {"development": "<dev_uri>", "main": "<main_uri>"}
    connection_config = Column(JSON, nullable=False)
    
    # Backend project allocation (NULL = unallocated)
    project_uid = Column(String(6), nullable=True, index=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    allocated_at = Column(DateTime(timezone=True), nullable=True)
    
    # Additional indexes for query optimization
    __table_args__ = (
        Index('idx_unallocated', 'project_uid', postgresql_where=(Column('project_uid').is_(None))),
    )
    
    def __repr__(self):
        return f"<SupabaseProjectPool(id={self.id}, supabase_project_id={self.supabase_project_id}, project_uid={self.project_uid})>"
    
    def is_allocated(self) -> bool:
        """Check if this Supabase project is allocated to a backend project"""
        return self.project_uid is not None
    
    def to_dict(self):
        """Convert model to dictionary"""
        return {
            'id': self.id,
            'supabase_project_id': self.supabase_project_id,
            'supabase_project_name': self.supabase_project_name,
            'api_keys': self.api_keys,
            'jwt_secrets': self.jwt_secrets,
            'connection_config': self.connection_config,
            'project_uid': self.project_uid,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'allocated_at': self.allocated_at.isoformat() if self.allocated_at else None,
            'is_allocated': self.is_allocated()
        }
