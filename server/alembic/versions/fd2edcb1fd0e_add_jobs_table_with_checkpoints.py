"""add_jobs_table_with_checkpoints

Revision ID: fd2edcb1fd0e
Revises: 6789abcd1234
Create Date: 2025-11-14 15:18:13.266010

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fd2edcb1fd0e'
down_revision: Union[str, Sequence[str], None] = '6789abcd1234'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - Create jobs table."""
    # Create ENUM types if they don't exist (using DO block for conditional creation)
    conn = op.get_bind()
    
    # Check and create jobtype enum
    conn.execute(sa.text("""
        DO $$ BEGIN
            CREATE TYPE jobtype AS ENUM ('CONTEXT', 'GENERATION');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """))
    
    # Check and create jobstatus enum
    conn.execute(sa.text("""
        DO $$ BEGIN
            CREATE TYPE jobstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """))
    
    # Check and create checkpointstatus enum
    conn.execute(sa.text("""
        DO $$ BEGIN
            CREATE TYPE checkpointstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """))
    
    # Commit the transaction so SQLAlchemy can see the new types
    conn.commit()
    
    # Create jobs table
    op.create_table(
        'jobs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('job_type', sa.Enum('CONTEXT', 'GENERATION', name='jobtype', create_type=False), nullable=False),
        sa.Column('job_name', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('job_status', sa.Enum('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED', name='jobstatus', create_type=False), nullable=False, server_default='PENDING'),
        sa.Column('current_checkpoint', sa.String(length=255), nullable=True),
        sa.Column('checkpoint_status', sa.Enum('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', name='checkpointstatus', create_type=False), nullable=False, server_default='PENDING'),
        sa.Column('completed_checkpoints', sa.Integer(), nullable=True, server_default='0'),
        sa.Column('failed_checkpoints', sa.Integer(), nullable=True, server_default='0'),
        sa.Column('checkpoints_history', sa.JSON(), nullable=True),
        sa.Column('context_history_id', sa.Integer(), nullable=True),
        sa.Column('chat_history_id', sa.Integer(), nullable=True),
        sa.Column('project_id', sa.Integer(), nullable=True),
        sa.Column('workspace_id', sa.Integer(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('input_data', sa.JSON(), nullable=True),
        sa.Column('output_data', sa.JSON(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes
    op.create_index(op.f('ix_jobs_id'), 'jobs', ['id'], unique=False)
    op.create_index(op.f('ix_jobs_job_type'), 'jobs', ['job_type'], unique=False)
    op.create_index(op.f('ix_jobs_job_status'), 'jobs', ['job_status'], unique=False)
    op.create_index(op.f('ix_jobs_checkpoint_status'), 'jobs', ['checkpoint_status'], unique=False)
    op.create_index(op.f('ix_jobs_context_history_id'), 'jobs', ['context_history_id'], unique=False)
    op.create_index(op.f('ix_jobs_chat_history_id'), 'jobs', ['chat_history_id'], unique=False)
    op.create_index(op.f('ix_jobs_project_id'), 'jobs', ['project_id'], unique=False)
    op.create_index(op.f('ix_jobs_workspace_id'), 'jobs', ['workspace_id'], unique=False)
    op.create_index(op.f('ix_jobs_user_id'), 'jobs', ['user_id'], unique=False)

    # Composite index for fast status queries (project_id + job_status + completed_at DESC)
    op.create_index('ix_jobs_project_status_completed', 'jobs', ['project_id', 'job_status', sa.text('completed_at DESC')], unique=False)

    # Create foreign key constraints
    op.create_foreign_key('fk_jobs_context_history_id', 'jobs', 'context_history', ['context_history_id'], ['id'])
    op.create_foreign_key('fk_jobs_chat_history_id', 'jobs', 'chat_history', ['chat_history_id'], ['id'])
    op.create_foreign_key('fk_jobs_project_id', 'jobs', 'projects', ['project_id'], ['id'])
    op.create_foreign_key('fk_jobs_workspace_id', 'jobs', 'workspaces', ['workspace_id'], ['id'])
    op.create_foreign_key('fk_jobs_user_id', 'jobs', 'users', ['user_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema - Drop jobs table."""
    # Drop foreign key constraints
    op.drop_constraint('fk_jobs_user_id', 'jobs', type_='foreignkey')
    op.drop_constraint('fk_jobs_workspace_id', 'jobs', type_='foreignkey')
    op.drop_constraint('fk_jobs_project_id', 'jobs', type_='foreignkey')
    op.drop_constraint('fk_jobs_chat_history_id', 'jobs', type_='foreignkey')
    op.drop_constraint('fk_jobs_context_history_id', 'jobs', type_='foreignkey')

    # Drop indexes
    op.drop_index('ix_jobs_project_status_completed', table_name='jobs')
    op.drop_index(op.f('ix_jobs_user_id'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_workspace_id'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_project_id'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_chat_history_id'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_context_history_id'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_checkpoint_status'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_job_status'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_job_type'), table_name='jobs')
    op.drop_index(op.f('ix_jobs_id'), table_name='jobs')

    # Drop table
    op.drop_table('jobs')

    # Drop ENUM types
    op.execute("DROP TYPE IF EXISTS checkpointstatus")
    op.execute("DROP TYPE IF EXISTS jobstatus")
    op.execute("DROP TYPE IF EXISTS jobtype")