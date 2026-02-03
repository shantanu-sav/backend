"""merge final heads: 5fdc3ffcd0af and abcdef123459

Revision ID: a1b2c3d4e5f6
Revises: 5fdc3ffcd0af, abcdef123459
Create Date: 2025-12-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = ('5fdc3ffcd0af', 'abcdef123459')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Merge two migration heads - no schema changes needed"""
    pass


def downgrade() -> None:
    """Downgrade not supported for merge migrations"""
    pass
