"""Add project_status JSON column to projects table

Revision ID: 6789abcd1234
Revises: 5332d50998fd
Create Date: 2025-11-11 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '6789abcd1234'
down_revision: Union[str, Sequence[str], None] = 'abcdef123457'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - Add project_status JSON column for checkpoint tracking."""
    # Add project_status column as JSON (nullable)
    op.add_column('projects', sa.Column('project_status', postgresql.JSON(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    """Downgrade schema - Remove project_status column."""
    op.drop_column('projects', 'project_status')
