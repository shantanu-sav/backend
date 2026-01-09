"""add backend urls to projects and deployments

Revision ID: backend_urls_001
Revises: supabase_pool_001
Create Date: 2026-01-08 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'backend_urls_001'
down_revision = 'supabase_pool_001'
branch_labels = None
depends_on = None


def upgrade():
    """Add backend_preview_url and backend_prod_url columns to projects and deployments tables"""
    
    # Add columns to projects table
    op.add_column('projects', sa.Column('backend_preview_url', sa.String(500), nullable=True))
    op.add_column('projects', sa.Column('backend_prod_url', sa.String(500), nullable=True))
    
    # Add columns to deployments table
    op.add_column('deployments', sa.Column('backend_preview_url', sa.String(500), nullable=True))
    op.add_column('deployments', sa.Column('backend_prod_url', sa.String(500), nullable=True))
    
    # Add indexes for efficient lookups
    op.create_index('idx_projects_backend_preview_url', 'projects', ['backend_preview_url'])
    op.create_index('idx_projects_backend_prod_url', 'projects', ['backend_prod_url'])
    op.create_index('idx_deployments_backend_preview_url', 'deployments', ['backend_preview_url'])
    op.create_index('idx_deployments_backend_prod_url', 'deployments', ['backend_prod_url'])


def downgrade():
    """Remove backend URL columns from projects and deployments tables"""
    
    # Drop indexes
    op.drop_index('idx_deployments_backend_prod_url', table_name='deployments')
    op.drop_index('idx_deployments_backend_preview_url', table_name='deployments')
    op.drop_index('idx_projects_backend_prod_url', table_name='projects')
    op.drop_index('idx_projects_backend_preview_url', table_name='projects')
    
    # Drop columns from deployments table
    op.drop_column('deployments', 'backend_prod_url')
    op.drop_column('deployments', 'backend_preview_url')
    
    # Drop columns from projects table
    op.drop_column('projects', 'backend_prod_url')
    op.drop_column('projects', 'backend_preview_url')
