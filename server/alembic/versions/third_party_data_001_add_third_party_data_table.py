"""Add third_party_data table

Revision ID: third_party_data_001
Revises: supabase_pool_001
Create Date: 2026-01-16 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'third_party_data_001'
down_revision: Union[str, Sequence[str], None] = 'backend_urls_001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - Create third_party_data table."""
    op.create_table(
        'third_party_data',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_uid', sa.String(length=6), nullable=False),
        sa.Column('service_name', sa.String(length=255), nullable=False),
        sa.Column('env_variables', sa.JSON(), nullable=True),
        sa.Column('deployment_target', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_uid'], ['projects.project_uid'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create indexes
    op.create_index(op.f('ix_third_party_data_id'), 'third_party_data', ['id'], unique=False)
    op.create_index(op.f('ix_third_party_data_project_uid'), 'third_party_data', ['project_uid'], unique=False)
    op.create_index(op.f('ix_third_party_data_service_name'), 'third_party_data', ['service_name'], unique=False)
    
    # Create composite index for common queries
    op.create_index(
        'ix_third_party_data_project_service',
        'third_party_data',
        ['project_uid', 'service_name'],
        unique=False
    )


def downgrade() -> None:
    """Downgrade schema - Drop third_party_data table."""
    # Drop indexes
    op.drop_index('ix_third_party_data_project_service', table_name='third_party_data')
    op.drop_index(op.f('ix_third_party_data_service_name'), table_name='third_party_data')
    op.drop_index(op.f('ix_third_party_data_project_uid'), table_name='third_party_data')
    op.drop_index(op.f('ix_third_party_data_id'), table_name='third_party_data')
    
    # Drop the table
    op.drop_table('third_party_data')
