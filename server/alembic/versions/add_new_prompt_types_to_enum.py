"""add_new_prompt_types_to_enum

Revision ID: add_prompt_types_001
Revises: 27c9ac004fac
Create Date: 2026-02-04 14:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'add_prompt_types_001'
down_revision: Union[str, Sequence[str], None] = ('27c9ac004fac', 'supabase_pool_002')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add new prompt types to the prompttype enum."""
    # PostgreSQL requires ALTER TYPE for enum values
    # Note: These operations can't be rolled back automatically
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'chat_generation'")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'project_summary_generation'")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'test_error_extraction'")
    op.execute("ALTER TYPE prompttype ADD VALUE IF NOT EXISTS 'dev_mode_detection'")


def downgrade() -> None:
    """Downgrade - Note: PostgreSQL doesn't support removing enum values directly.
    
    To properly downgrade, you would need to:
    1. Remove any rows using the new enum values
    2. Create a new enum without the values
    3. Alter the column to use the new enum
    4. Drop the old enum
    
    This is not implemented here as it's destructive and complex.
    """
    pass
