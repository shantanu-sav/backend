"""Add idempotency_key columns for request deduplication

Revision ID: idempotency_keys_001
Revises: 5332d50998fd
Create Date: 2025-11-21 00:00:00.000000

This migration adds idempotency_key columns to tables that require
idempotent operations across multiple backend instances.

Tables affected:
- projects: For create/update/delete/clone operations
- project_snapshots: For create/restore/delete operations (if exists)
- users: For create/update/delete operations
- workspaces: For create/update/delete operations
- workspace_members: For add/update/remove operations (if exists)
- knowledge_items: For create/update/delete operations (if exists)

The idempotency_key is optional and only populated when client provides
the Idempotency-Key header. It's used for caching responses in Redis
and preventing duplicate operations.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'idempotency_keys_001'
down_revision: Union[str, Sequence[str], None] = '5332d50998fd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Add idempotency_key columns to relevant tables.
    
    The column is nullable since not all operations will use it.
    An index is added for fast lookups during duplicate detection.
    """
    # Add idempotency_key to projects table
    op.add_column(
        'projects',
        sa.Column('idempotency_key', sa.String(255), nullable=True)
    )
    op.create_index(
        'idx_projects_idempotency_key',
        'projects',
        ['idempotency_key'],
        unique=False
    )
    
    # Add idempotency_key to users table
    op.add_column(
        'users',
        sa.Column('idempotency_key', sa.String(255), nullable=True)
    )
    op.create_index(
        'idx_users_idempotency_key',
        'users',
        ['idempotency_key'],
        unique=False
    )
    
    # Add idempotency_key to workspaces table
    op.add_column(
        'workspaces',
        sa.Column('idempotency_key', sa.String(255), nullable=True)
    )
    op.create_index(
        'idx_workspaces_idempotency_key',
        'workspaces',
        ['idempotency_key'],
        unique=False
    )
    
    # Add idempotency_key to project_snapshots table (if exists)
    # Check if table exists first to avoid errors
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    tables = inspector.get_table_names()
    
    if 'project_snapshots' in tables:
        op.add_column(
            'project_snapshots',
            sa.Column('idempotency_key', sa.String(255), nullable=True)
        )
        op.create_index(
            'idx_project_snapshots_idempotency_key',
            'project_snapshots',
            ['idempotency_key'],
            unique=False
        )
    
    # Add idempotency_key to workspace_members table (if exists)
    if 'workspace_members' in tables:
        op.add_column(
            'workspace_members',
            sa.Column('idempotency_key', sa.String(255), nullable=True)
        )
        op.create_index(
            'idx_workspace_members_idempotency_key',
            'workspace_members',
            ['idempotency_key'],
            unique=False
        )
    
    # Add idempotency_key to knowledge_items table (if exists)
    if 'knowledge_items' in tables:
        op.add_column(
            'knowledge_items',
            sa.Column('idempotency_key', sa.String(255), nullable=True)
        )
        op.create_index(
            'idx_knowledge_items_idempotency_key',
            'knowledge_items',
            ['idempotency_key'],
            unique=False
        )


def downgrade() -> None:
    """
    Remove idempotency_key columns and indexes.
    
    Reverses the changes made in upgrade().
    """
    # Check which tables exist
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    tables = inspector.get_table_names()
    
    # Drop from projects table
    op.drop_index('idx_projects_idempotency_key', table_name='projects')
    op.drop_column('projects', 'idempotency_key')
    
    # Drop from users table
    op.drop_index('idx_users_idempotency_key', table_name='users')
    op.drop_column('users', 'idempotency_key')
    
    # Drop from workspaces table
    op.drop_index('idx_workspaces_idempotency_key', table_name='workspaces')
    op.drop_column('workspaces', 'idempotency_key')
    
    # Drop from project_snapshots table (if exists)
    if 'project_snapshots' in tables:
        op.drop_index('idx_project_snapshots_idempotency_key', table_name='project_snapshots')
        op.drop_column('project_snapshots', 'idempotency_key')
    
    # Drop from workspace_members table (if exists)
    if 'workspace_members' in tables:
        op.drop_index('idx_workspace_members_idempotency_key', table_name='workspace_members')
        op.drop_column('workspace_members', 'idempotency_key')
    
    # Drop from knowledge_items table (if exists)
    if 'knowledge_items' in tables:
        op.drop_index('idx_knowledge_items_idempotency_key', table_name='knowledge_items')
        op.drop_column('knowledge_items', 'idempotency_key')
