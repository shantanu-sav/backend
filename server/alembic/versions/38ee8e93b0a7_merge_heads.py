"""merge_heads

Revision ID: 38ee8e93b0a7
Revises: abcdef123458, remove_project_status
Create Date: 2025-11-26 16:15:39.107341

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '38ee8e93b0a7'
down_revision: Union[str, Sequence[str], None] = ('abcdef123458', 'remove_project_status')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
