"""Remove knowledge_categories foreign key constraint

Revision ID: b189902f13c8
Revises: c0e938508999
Create Date: 2025-09-10 16:13:08.058209

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b189902f13c8'
down_revision: Union[str, Sequence[str], None] = 'c0e938508999'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Remove foreign key constraint to knowledge_categories table."""
    
    # For SQLite, we need to recreate the table without the foreign key constraint
    # First, create a new table with the same structure but without the FK constraint
    op.create_table('knowledge_items_new',
        sa.Column('id', sa.INTEGER(), nullable=False),
        sa.Column('title', sa.VARCHAR(length=255), nullable=False),
        sa.Column('slug', sa.VARCHAR(length=255), nullable=False),
        sa.Column('content', sa.TEXT(), nullable=True),  # Changed to nullable
        sa.Column('summary', sa.TEXT(), nullable=True),
        sa.Column('knowledge_type', sa.VARCHAR(length=14), nullable=True),  # Changed to nullable
        sa.Column('status', sa.VARCHAR(length=10), nullable=True),  # Changed to nullable
        sa.Column('access_level', sa.VARCHAR(length=9), nullable=True),  # Changed to nullable
        sa.Column('tags', sa.JSON(), nullable=True),
        sa.Column('content_metadata', sa.JSON(), nullable=True),
        sa.Column('category_id', sa.INTEGER(), nullable=True),  # No FK constraint
        sa.Column('workspace_id', sa.INTEGER(), nullable=True),
        sa.Column('creator_id', sa.INTEGER(), nullable=False),
        sa.Column('view_count', sa.INTEGER(), nullable=True, default=0),
        sa.Column('usage_count', sa.INTEGER(), nullable=True, default=0),
        sa.Column('created_at', sa.DATETIME(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('updated_at', sa.DATETIME(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('last_used_at', sa.DATETIME(timezone=True), nullable=True),
        sa.Column('description', sa.TEXT(), nullable=True),
        sa.Column('file_type', sa.VARCHAR(length=8), nullable=False),
        sa.Column('file_name', sa.VARCHAR(length=255), nullable=False),
        sa.Column('file_path', sa.VARCHAR(length=500), nullable=True),
        sa.Column('file_data', sa.BLOB(), nullable=True),
        sa.Column('file_size', sa.INTEGER(), nullable=True),
        sa.Column('mime_type', sa.VARCHAR(length=100), nullable=True),
        sa.Column('is_public', sa.BOOLEAN(), nullable=False),
        sa.Column('user_id', sa.INTEGER(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['creator_id'], ['users.id'], ),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], )
    )
    
    # Create indexes for the new table
    op.create_index('ix_knowledge_items_id_new', 'knowledge_items_new', ['id'], unique=False)
    op.create_index('ix_knowledge_items_title_new', 'knowledge_items_new', ['title'], unique=False)
    op.create_index('ix_knowledge_items_slug_new', 'knowledge_items_new', ['slug'], unique=False)
    op.create_index('ix_knowledge_items_knowledge_type_new', 'knowledge_items_new', ['knowledge_type'], unique=False)
    op.create_index('ix_knowledge_items_file_type_new', 'knowledge_items_new', ['file_type'], unique=False)
    
    # Copy data from old table to new table
    op.execute('''
        INSERT INTO knowledge_items_new 
        SELECT id, title, slug, content, summary, knowledge_type, status, access_level, 
               tags, content_metadata, category_id, workspace_id, creator_id, view_count, 
               usage_count, created_at, updated_at, last_used_at, description, file_type, 
               file_name, file_path, file_data, file_size, mime_type, is_public, user_id
        FROM knowledge_items
    ''')
    
    # Drop old table
    op.drop_table('knowledge_items')
    
    # Rename new table to original name
    op.execute('ALTER TABLE knowledge_items_new RENAME TO knowledge_items')
    
    # Rename indexes back to original names
    op.execute('DROP INDEX ix_knowledge_items_id_new')
    op.execute('DROP INDEX ix_knowledge_items_title_new')
    op.execute('DROP INDEX ix_knowledge_items_slug_new')
    op.execute('DROP INDEX ix_knowledge_items_knowledge_type_new')
    op.execute('DROP INDEX ix_knowledge_items_file_type_new')
    
    op.create_index('ix_knowledge_items_id', 'knowledge_items', ['id'], unique=False)
    op.create_index('ix_knowledge_items_title', 'knowledge_items', ['title'], unique=False)
    op.create_index('ix_knowledge_items_slug', 'knowledge_items', ['slug'], unique=False)
    op.create_index('ix_knowledge_items_knowledge_type', 'knowledge_items', ['knowledge_type'], unique=False)
    op.create_index('ix_knowledge_items_file_type', 'knowledge_items', ['file_type'], unique=False)


def downgrade() -> None:
    """Downgrade schema - this would restore the FK constraint but we can't do that without the knowledge_categories table."""
    # This is not reversible without recreating the knowledge_categories table
    pass
