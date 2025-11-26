"""add_dev_mode_to_projects

Revision ID: abcdef123459
Revises: abcdef123458
Create Date: 2025-11-25 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'abcdef123459'
down_revision = 'abcdef123458'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add dev_mode column to projects table"""
    # Add dev_mode column as nullable with default value False
    op.add_column('projects', sa.Column('dev_mode', sa.Boolean(), nullable=True, server_default=sa.false()))


def downgrade() -> None:
    """Remove dev_mode column from projects table"""
    op.drop_column('projects', 'dev_mode')
