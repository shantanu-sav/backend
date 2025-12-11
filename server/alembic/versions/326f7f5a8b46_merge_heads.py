"""merge_heads

Revision ID: 326f7f5a8b46
Revises: idempotency_keys_001, remove_project_status
Create Date: 2025-11-22 13:38:33.035103

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '326f7f5a8b46'
down_revision: Union[str, Sequence[str], None] = ('idempotency_keys_001', 'remove_project_status')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
