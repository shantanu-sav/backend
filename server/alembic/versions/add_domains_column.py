"""Add domains column to projects table

Revision ID: add_domains_column
Revises: abcdef123456
Create Date: 2025-10-13 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers
revision = 'abcdef123457'
down_revision = '5332d50998fd'  # Update this to your latest migration
branch_labels = None
depends_on = None

def upgrade():
    """Add domains column to projects table"""
    # Add domains column as JSON to store list of AI-generated domain names
    op.add_column('projects', sa.Column('domains', sa.JSON(), nullable=True))

def downgrade():
    """Remove domains column from projects table"""
    op.drop_column('projects', 'domains')