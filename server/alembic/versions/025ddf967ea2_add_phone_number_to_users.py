"""add_phone_number_to_users

Revision ID: 025ddf967ea2
Revises: a54d832d31dd
Create Date: 2025-09-03 16:15:10.838498

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '025ddf967ea2'
down_revision: Union[str, Sequence[str], None] = 'a54d832d31dd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
