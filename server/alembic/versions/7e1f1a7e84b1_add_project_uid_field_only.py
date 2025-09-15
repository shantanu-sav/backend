"""Add project_uid field only

Revision ID: 7e1f1a7e84b1
Revises: bb4e64553284
Create Date: 2025-09-10 16:14:38.795862

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7e1f1a7e84b1'
down_revision: Union[str, Sequence[str], None] = 'b189902f13c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add project_uid field to projects table."""
    # Generate unique project_uid values for existing projects that don't have one
    import string
    import random
    
    # Get current database connection
    conn = op.get_bind()
    
    # Fetch existing projects without project_uid
    projects = conn.execute(sa.text("SELECT id FROM projects WHERE project_uid IS NULL")).fetchall()
    
    # Generate unique project_uid for each existing project that needs one
    used_uids = set()
    # First, get existing UIDs to avoid duplicates
    existing_uids = conn.execute(sa.text("SELECT project_uid FROM projects WHERE project_uid IS NOT NULL")).fetchall()
    used_uids.update([uid[0] for uid in existing_uids])
    
    for project in projects:
        while True:
            project_uid = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
            if project_uid not in used_uids:
                used_uids.add(project_uid)
                conn.execute(
                    sa.text("UPDATE projects SET project_uid = :uid WHERE id = :id"),
                    {"uid": project_uid, "id": project[0]}
                )
                break
    
    # Add the unique index if it doesn't exist
    try:
        op.create_index(op.f('ix_projects_project_uid'), 'projects', ['project_uid'], unique=True)
    except Exception:
        # Index might already exist, ignore the error
        pass


def downgrade() -> None:
    """Remove project_uid field."""
    op.drop_index(op.f('ix_projects_project_uid'), table_name='projects')
    op.drop_column('projects', 'project_uid')
