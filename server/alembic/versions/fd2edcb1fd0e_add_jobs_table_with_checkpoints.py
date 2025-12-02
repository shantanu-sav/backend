"""add_jobs_table_with_checkpoints

Revision ID: fd2edcb1fd0e
Revises: 6789abcd1234
Create Date: 2025-11-14 15:18:13.266010

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'fd2edcb1fd0e'
down_revision: Union[str, Sequence[str], None] = '6789abcd1234'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - Create jobs table."""
    # Drop table if it exists (in case of failed previous migration)
    op.execute("DROP TABLE IF EXISTS jobs CASCADE")
    
    # Drop ENUM types if they exist (clean slate)
    op.execute("DROP TYPE IF EXISTS checkpointstatus")
    op.execute("DROP TYPE IF EXISTS jobstatus")
    op.execute("DROP TYPE IF EXISTS jobtype")
    
    # Create ENUM types fresh
    op.execute("CREATE TYPE jobtype AS ENUM ('CONTEXT', 'GENERATION')")
    op.execute("CREATE TYPE jobstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')")
    op.execute("CREATE TYPE checkpointstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')")
    
    # Create jobs table using raw SQL type references
    op.execute("""
        CREATE TABLE jobs (
            id SERIAL PRIMARY KEY,
            job_type jobtype NOT NULL,
            job_name VARCHAR(255) NOT NULL,
            description TEXT,
            job_status jobstatus NOT NULL DEFAULT 'PENDING',
            current_checkpoint VARCHAR(255),
            checkpoint_status checkpointstatus NOT NULL DEFAULT 'PENDING',
            completed_checkpoints INTEGER DEFAULT 0,
            failed_checkpoints INTEGER DEFAULT 0,
            checkpoints_history JSONB,
            context_history_id INTEGER REFERENCES context_history(id),
            chat_history_id INTEGER REFERENCES chat_history(id),
            project_id INTEGER REFERENCES projects(id),
            workspace_id INTEGER REFERENCES workspaces(id),
            user_id INTEGER NOT NULL REFERENCES users(id),
            input_data JSONB,
            output_data JSONB,
            error_message TEXT,
            started_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        
        -- Create indexes
        CREATE INDEX ix_jobs_id ON jobs(id);
        CREATE INDEX ix_jobs_job_type ON jobs(job_type);
        CREATE INDEX ix_jobs_job_status ON jobs(job_status);
        CREATE INDEX ix_jobs_checkpoint_status ON jobs(checkpoint_status);
        CREATE INDEX ix_jobs_context_history_id ON jobs(context_history_id);
        CREATE INDEX ix_jobs_chat_history_id ON jobs(chat_history_id);
        CREATE INDEX ix_jobs_project_id ON jobs(project_id);
        CREATE INDEX ix_jobs_workspace_id ON jobs(workspace_id);
        CREATE INDEX ix_jobs_user_id ON jobs(user_id);
        CREATE INDEX ix_jobs_project_status_completed ON jobs(project_id, job_status, completed_at DESC);
    """)


def downgrade() -> None:
    """Downgrade schema - Drop jobs table."""
    # Drop table (foreign keys and indexes will be dropped automatically)
    op.execute("DROP TABLE IF EXISTS jobs")

    # Drop ENUM types
    op.execute("DROP TYPE IF EXISTS checkpointstatus")
    op.execute("DROP TYPE IF EXISTS jobstatus")
    op.execute("DROP TYPE IF EXISTS jobtype")