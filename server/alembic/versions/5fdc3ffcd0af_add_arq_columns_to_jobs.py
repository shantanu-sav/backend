"""add_arq_columns_to_jobs

Revision ID: 5fdc3ffcd0af
Revises: c1d2e3f4a5b6
Create Date: 2025-12-02 22:16:09.014767

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5fdc3ffcd0af'
down_revision: Union[str, Sequence[str], None] = 'c1d2e3f4a5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add ARQ job tracking columns to jobs table."""
    # Add arq_job_id column with index
    op.add_column('jobs', sa.Column('arq_job_id', sa.String(length=255), nullable=True))
    op.create_index('ix_jobs_arq_job_id', 'jobs', ['arq_job_id'], unique=False)
    
    # Add arq_queue_name column
    op.add_column('jobs', sa.Column('arq_queue_name', sa.String(length=100), nullable=True))


def downgrade() -> None:
    """Remove ARQ job tracking columns from jobs table."""
    # Drop index first
    op.drop_index('ix_jobs_arq_job_id', table_name='jobs')
    
    # Drop columns
    op.drop_column('jobs', 'arq_queue_name')
    op.drop_column('jobs', 'arq_job_id')
