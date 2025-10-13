"""Change deleted_at DateTime column to is_deleted Boolean column

Revision ID: abcdef123456
Revises: 12345678abcd
Create Date: 2025-10-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers switched, used by Alembic.
revision: str = 'abcdef123456'
down_revision: Union[str, None] = 'a016fd2776f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    
    # Add is_deleted Boolean column with default False 
    op.add_column('projects', sa.Column('is_deleted', sa.Boolean(), nullable=False, server_default='false'))


def downgrade() -> None:
    # Drop the is_deleted column
    op.drop_column('projects', 'is_deleted')