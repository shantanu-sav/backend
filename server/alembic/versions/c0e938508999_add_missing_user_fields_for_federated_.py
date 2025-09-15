"""Add missing user fields for federated auth

Revision ID: c0e938508999
Revises: d9265d76ec07
Create Date: 2025-09-03 16:20:46.570290

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c0e938508999'
down_revision: Union[str, Sequence[str], None] = 'd9265d76ec07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add missing fields to users table
    op.add_column('users', sa.Column('parent_status', sa.Enum('PENDING_VERIFICATION', 'DEACTIVATED_BY_USER', 'DEACTIVATED_BY_PARENT', 'ACTIVE', name='parentstatus'), nullable=False, server_default='PENDING_VERIFICATION'))
    op.add_column('users', sa.Column('phone_number', sa.String(length=20), nullable=True))
    op.add_column('users', sa.Column('first_name', sa.String(length=255), nullable=True))
    op.add_column('users', sa.Column('last_name', sa.String(length=255), nullable=True))
    op.add_column('users', sa.Column('additional_info', sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # Remove the added fields
    op.drop_column('users', 'additional_info')
    op.drop_column('users', 'last_name')
    op.drop_column('users', 'first_name')
    op.drop_column('users', 'phone_number')
    op.drop_column('users', 'parent_status')
