"""add_missing_prompt_types_to_enum

Revision ID: dec40da13271
Revises: supabase_pool_002
Create Date: 2026-02-05 10:04:19.287657

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dec40da13271'
down_revision: Union[str, Sequence[str], None] = 'supabase_pool_002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add missing prompt types to the prompttype enum
    # Using raw SQL to add enum values (must be outside transaction)
    op.execute("COMMIT")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'CHAT_GENERATION'")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'PROJECT_SUMMARY_GENERATION'")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'TEST_ERROR_EXTRACTION'")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'DEV_MODE_DETECTION'")


def downgrade() -> None:
    """Downgrade schema."""
    # Note: PostgreSQL does not support removing enum values
    # This would require recreating the enum type and all dependent columns
    pass
