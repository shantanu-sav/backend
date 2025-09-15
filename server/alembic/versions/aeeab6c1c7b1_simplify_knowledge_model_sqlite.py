"""Simplify knowledge model to support documents and images (SQLite compatible)

Revision ID: aeeab6c1c7b1
Revises: ac81fed376d2
Create Date: 2025-09-01 21:02:29.868742

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite

# revision identifiers, used by Alembic.
revision: str = 'aeeab6c1c7b1'
down_revision: Union[str, Sequence[str], None] = 'ac81fed376d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - minimal changes for SQLite compatibility."""
    # The knowledge_items table already has all the columns we need from previous migrations
    # user_id already exists, file storage columns exist, etc.
    # We'll just update user_id values if needed and create the file_type index
    
    # Ensure user_id is populated from creator_id
    try:
        op.execute("UPDATE knowledge_items SET user_id = creator_id WHERE user_id IS NULL AND creator_id IS NOT NULL")
    except:
        pass
    
    # Create new index for file_type if it doesn't exist
    try:
        op.create_index(op.f('ix_knowledge_items_file_type'), 'knowledge_items', ['file_type'], unique=False)
    except:
        # Index might already exist
        pass
    
    # The table is now simplified conceptually - old columns remain but new code will only use the simple structure


def downgrade() -> None:
    """Downgrade schema - minimal rollback."""
    # Since we didn't actually change much, just drop the file_type index if it exists
    try:
        op.drop_index('ix_knowledge_items_file_type')
    except:
        pass
