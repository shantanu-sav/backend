"""add_phone_number_and_update_user_fields

Revision ID: d9265d76ec07
Revises: 025ddf967ea2
Create Date: 2025-09-03 16:16:51.862241

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd9265d76ec07'
down_revision: Union[str, Sequence[str], None] = '025ddf967ea2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
