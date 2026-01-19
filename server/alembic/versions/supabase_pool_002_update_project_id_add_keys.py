"""update supabase_project_id to json and add api_keys jwt_secrets

Revision ID: supabase_pool_002
Revises: supabase_pool_001
Create Date: 2026-01-19 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'supabase_pool_002'
down_revision = 'third_party_data_001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """
    Upgrade database schema:
    1. Change supabase_project_id from String to JSON
    2. Add api_keys column (JSON)
    3. Add jwt_secrets column (JSON)
    """
    # Drop the unique constraint and index on supabase_project_id before altering
    op.drop_constraint('supabase_projects_pool_supabase_project_id_key', 'supabase_projects_pool', type_='unique')
    op.drop_index('ix_supabase_projects_pool_supabase_project_id', table_name='supabase_projects_pool')
    
    # Change supabase_project_id from String to JSON
    # Note: Existing data will need manual migration if any exists
    op.alter_column('supabase_projects_pool', 'supabase_project_id',
                    existing_type=sa.String(length=255),
                    type_=postgresql.JSON(astext_type=sa.Text()),
                    existing_nullable=False,
                    postgresql_using='supabase_project_id::json')
    
    # Add new columns
    op.add_column('supabase_projects_pool', 
                  sa.Column('api_keys', postgresql.JSON(astext_type=sa.Text()), nullable=False, 
                           server_default='{}'))
    
    op.add_column('supabase_projects_pool', 
                  sa.Column('jwt_secrets', postgresql.JSON(astext_type=sa.Text()), nullable=False,
                           server_default='{}'))
    
    # Remove server defaults after adding columns
    op.alter_column('supabase_projects_pool', 'api_keys', server_default=None)
    op.alter_column('supabase_projects_pool', 'jwt_secrets', server_default=None)


def downgrade() -> None:
    """
    Downgrade database schema:
    1. Remove jwt_secrets column
    2. Remove api_keys column
    3. Change supabase_project_id back to String
    """
    # Drop new columns
    op.drop_column('supabase_projects_pool', 'jwt_secrets')
    op.drop_column('supabase_projects_pool', 'api_keys')
    
    # Change supabase_project_id back from JSON to String
    # Note: This will lose structure if data exists
    op.alter_column('supabase_projects_pool', 'supabase_project_id',
                    existing_type=postgresql.JSON(astext_type=sa.Text()),
                    type_=sa.String(length=255),
                    existing_nullable=False)
    
    # Re-add the unique constraint and index
    op.create_unique_constraint('supabase_projects_pool_supabase_project_id_key', 
                               'supabase_projects_pool', ['supabase_project_id'])
    op.create_index('ix_supabase_projects_pool_supabase_project_id', 
                   'supabase_projects_pool', ['supabase_project_id'], unique=False)
