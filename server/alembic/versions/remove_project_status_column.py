"""Remove project_status column from projects table

Revision ID: remove_project_status
Revises: fd2edcb1fd0e
Create Date: 2025-11-14

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'remove_project_status'
down_revision = 'fd2edcb1fd0e'  # Update this to point to your latest migration
branch_labels = None
depends_on = None


def upgrade():
    """Remove project_status column - data now stored in jobs.checkpoints_history"""
    op.drop_column('projects', 'project_status')


def downgrade():
    """Re-add project_status column if needed"""
    op.add_column('projects', sa.Column('project_status', postgresql.JSON(astext_type=sa.Text()), nullable=True))
