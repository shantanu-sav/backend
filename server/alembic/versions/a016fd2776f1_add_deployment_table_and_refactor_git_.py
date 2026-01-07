"""Add deployment table and refactor git info

Revision ID: a016fd2776f1
Revises: 028f80d7cefb
Create Date: 2025-09-26 13:58:32.003398

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a016fd2776f1'
down_revision: Union[str, Sequence[str], None] = '028f80d7cefb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ### Create deployments table first ###
    op.create_table('deployments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    sa.Column('deployment_type', sa.Enum('DEVELOPMENT', 'STAGING', 'PRODUCTION', name='deploymenttype'), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'BUILDING', 'DEPLOYED', 'FAILED', 'INACTIVE', name='deploymentstatus'), nullable=False),
    sa.Column('dev_connection_string', sa.String(length=1000), nullable=True),
    sa.Column('prod_connection_string', sa.String(length=1000), nullable=True),
    sa.Column('github_repo_url', sa.String(length=500), nullable=True),
    sa.Column('git_status', sa.String(length=50), nullable=True),
    sa.Column('last_commit_hash', sa.String(length=40), nullable=True),
    sa.Column('last_commit_message', sa.Text(), nullable=True),
    sa.Column('prod_url', sa.String(length=500), nullable=True),
    sa.Column('preview_url', sa.String(length=500), nullable=True),
    sa.Column('db_conn_dev_string', sa.String(length=500), nullable=True),
    sa.Column('db_conn_prod_string', sa.String(length=500), nullable=True),
    sa.Column('build_logs', sa.Text(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('deployment_config', sa.Text(), nullable=True),
    sa.Column('deployment_metadata', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('deployed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_build_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_deployments_id'), 'deployments', ['id'], unique=False)
    
    # ### Add deployment_id to projects table ###
    op.add_column('projects', sa.Column('deployment_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_projects_deployment_id', 'projects', 'deployments', ['deployment_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    # ### Remove deployment_id from projects table ###
    op.drop_constraint('fk_projects_deployment_id', 'projects', type_='foreignkey')
    op.drop_column('projects', 'deployment_id')
    
    # ### Drop deployments table ###
    op.drop_index(op.f('ix_deployments_id'), table_name='deployments')
    op.drop_table('deployments')
