"""Add supabase_projects_pool table

Revision ID: supabase_pool_001
Revises: merge_final_heads_5fdc_abcd
Create Date: 2026-01-08 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'supabase_pool_001'
down_revision: Union[str, Sequence[str], None] = 'merge_final_heads_5fdc_abcd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - Create supabase_projects_pool table."""
    op.create_table(
        'supabase_projects_pool',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('supabase_project_id', sa.String(length=255), nullable=False),
        sa.Column('supabase_project_name', sa.String(length=255), nullable=False),
        sa.Column('connection_config', sa.JSON(), nullable=False),
        sa.Column('project_uid', sa.String(length=6), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('allocated_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create indexes
    op.create_index(op.f('ix_supabase_projects_pool_id'), 'supabase_projects_pool', ['id'], unique=False)
    op.create_index(op.f('ix_supabase_projects_pool_supabase_project_id'), 'supabase_projects_pool', ['supabase_project_id'], unique=True)
    op.create_index(op.f('ix_supabase_projects_pool_project_uid'), 'supabase_projects_pool', ['project_uid'], unique=False)
    
    # Create partial index for unallocated projects (where project_uid IS NULL)
    # This optimizes queries for finding available projects
    op.execute(
        """
        CREATE INDEX idx_unallocated 
        ON supabase_projects_pool (project_uid) 
        WHERE project_uid IS NULL
        """
    )


def downgrade() -> None:
    """Downgrade schema - Drop supabase_projects_pool table."""
    # Drop the partial index first
    op.execute("DROP INDEX IF EXISTS idx_unallocated")
    
    # Drop regular indexes
    op.drop_index(op.f('ix_supabase_projects_pool_project_uid'), table_name='supabase_projects_pool')
    op.drop_index(op.f('ix_supabase_projects_pool_supabase_project_id'), table_name='supabase_projects_pool')
    op.drop_index(op.f('ix_supabase_projects_pool_id'), table_name='supabase_projects_pool')
    
    # Drop the table
    op.drop_table('supabase_projects_pool')
