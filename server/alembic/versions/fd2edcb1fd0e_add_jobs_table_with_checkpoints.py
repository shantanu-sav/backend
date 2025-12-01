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
    # Create ENUM types (use IF NOT EXISTS to handle idempotency)
    op.execute("CREATE TYPE IF NOT EXISTS jobtype AS ENUM ('CONTEXT', 'GENERATION')")
    op.execute("CREATE TYPE IF NOT EXISTS jobstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED')")
    op.execute("CREATE TYPE IF NOT EXISTS checkpointstatus AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')")
    
    # Create jobs table using raw SQL to avoid SQLAlchemy's automatic ENUM type creation
    # This is necessary because SQLAlchemy will try to create the types even with create_type=False
    op.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER NOT NULL PRIMARY KEY,
            arq_job_id VARCHAR(255),
            arq_queue_name VARCHAR(100),
            job_type jobtype NOT NULL,
            job_name VARCHAR(255) NOT NULL,
            description TEXT,
            job_status jobstatus NOT NULL DEFAULT 'PENDING',
            current_checkpoint VARCHAR(255),
            checkpoint_status checkpointstatus NOT NULL DEFAULT 'PENDING',
            completed_checkpoints INTEGER DEFAULT 0,
            failed_checkpoints INTEGER DEFAULT 0,
            checkpoints_history JSONB,
            context_history_id INTEGER,
            chat_history_id INTEGER,
            project_id INTEGER,
            workspace_id INTEGER,
            user_id INTEGER NOT NULL,
            input_data JSONB,
            output_data JSONB,
            error_message TEXT,
            started_at TIMESTAMP WITH TIME ZONE,
            completed_at TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
        )
    """)
    
    # Create indexes
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_id ON jobs(id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_arq_job_id ON jobs(arq_job_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_job_type ON jobs(job_type)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_job_status ON jobs(job_status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_checkpoint_status ON jobs(checkpoint_status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_context_history_id ON jobs(context_history_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_chat_history_id ON jobs(chat_history_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_project_id ON jobs(project_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_workspace_id ON jobs(workspace_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_user_id ON jobs(user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_jobs_project_status_completed ON jobs(project_id, job_status, completed_at DESC)")
    
    # Create foreign key constraints
    op.execute("""
        ALTER TABLE jobs
        ADD CONSTRAINT fk_jobs_context_history_id FOREIGN KEY (context_history_id) REFERENCES context_history(id),
        ADD CONSTRAINT fk_jobs_chat_history_id FOREIGN KEY (chat_history_id) REFERENCES chat_history(id),
        ADD CONSTRAINT fk_jobs_project_id FOREIGN KEY (project_id) REFERENCES projects(id),
        ADD CONSTRAINT fk_jobs_workspace_id FOREIGN KEY (workspace_id) REFERENCES workspaces(id),
        ADD CONSTRAINT fk_jobs_user_id FOREIGN KEY (user_id) REFERENCES users(id)
    """)


def downgrade() -> None:
    """Downgrade schema - Drop jobs table."""
    # Drop table (cascading will remove foreign keys and indexes)
    op.execute("DROP TABLE IF EXISTS jobs CASCADE")
    
    # Drop ENUM types (in reverse order of creation)
    op.execute("DROP TYPE IF EXISTS checkpointstatus CASCADE")
    op.execute("DROP TYPE IF EXISTS jobstatus CASCADE")
    op.execute("DROP TYPE IF EXISTS jobtype CASCADE")
