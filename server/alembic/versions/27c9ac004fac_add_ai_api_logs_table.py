"""add_ai_api_logs_table

Revision ID: 27c9ac004fac
Revises: abcdef123457
Create Date: 2025-11-20 21:05:28.174711

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '27c9ac004fac'
down_revision: Union[str, Sequence[str], None] = 'abcdef123457'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'ai_api_logs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('project_uid', sa.String(length=6), nullable=True),
        sa.Column('ai_provider', sa.Enum('OPENAI', 'ANTHROPIC', 'CLAUDE', name='aiprovider'), nullable=False),
        sa.Column('model', sa.String(length=100), nullable=False),
        sa.Column('prompt_type', sa.Enum('PROJECT_NAME_GENERATION', 'BUSINESS_CONTEXT_GENERATION', 'QUESTION_GENERATION', 'WEBSITE_GENERATION', 'CUSTOM_MODIFICATION', 'GENERAL_QUERY', name='prompttype'), nullable=False),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('total_tokens', sa.Integer(), nullable=True),
        sa.Column('execution_seconds', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['project_uid'], ['projects.project_uid'], ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ai_api_logs_ai_provider'), 'ai_api_logs', ['ai_provider'], unique=False)
    op.create_index(op.f('ix_ai_api_logs_created_at'), 'ai_api_logs', ['created_at'], unique=False)
    op.create_index(op.f('ix_ai_api_logs_id'), 'ai_api_logs', ['id'], unique=False)
    op.create_index(op.f('ix_ai_api_logs_project_uid'), 'ai_api_logs', ['project_uid'], unique=False)
    op.create_index(op.f('ix_ai_api_logs_prompt_type'), 'ai_api_logs', ['prompt_type'], unique=False)
    op.create_index(op.f('ix_ai_api_logs_user_id'), 'ai_api_logs', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_ai_api_logs_user_id'), table_name='ai_api_logs')
    op.drop_index(op.f('ix_ai_api_logs_prompt_type'), table_name='ai_api_logs')
    op.drop_index(op.f('ix_ai_api_logs_project_uid'), table_name='ai_api_logs')
    op.drop_index(op.f('ix_ai_api_logs_id'), table_name='ai_api_logs')
    op.drop_index(op.f('ix_ai_api_logs_created_at'), table_name='ai_api_logs')
    op.drop_index(op.f('ix_ai_api_logs_ai_provider'), table_name='ai_api_logs')
    op.drop_table('ai_api_logs')
