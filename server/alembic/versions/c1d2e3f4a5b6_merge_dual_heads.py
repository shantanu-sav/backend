"""merge dual heads 326f7f5a8b46 + 38ee8e93b0a7

Revision ID: c1d2e3f4a5b6
Revises: 326f7f5a8b46, 38ee8e93b0a7
Create Date: 2025-12-01 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = ('326f7f5a8b46', '38ee8e93b0a7')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
