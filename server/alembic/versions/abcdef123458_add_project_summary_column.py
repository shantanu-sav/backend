"""add project_summary column to projects table

Revision ID: abcdef123458
Revises: 27c9ac004fac
Create Date: 2025-11-24

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'abcdef123458'
down_revision = '27c9ac004fac'
branch_labels = None
depends_on = None


def upgrade():
    """Add project_summary column to projects table"""
    op.add_column('projects', sa.Column('project_summary', sa.Text(), nullable=True))


def downgrade():
    """Remove project_summary column from projects table"""
    op.drop_column('projects', 'project_summary')
