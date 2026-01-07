import os
import sys
from logging.config import fileConfig
import logging

from sqlalchemy import engine_from_config, create_engine, text
from sqlalchemy import pool

from alembic import context

# Add the app directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Set up logging for better debugging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

try:
    # Import our models and database configuration
    from app.core.config import settings
    from app.models.base import Base

    # Import all models to ensure they are registered with Base.metadata
    from app.models.user import User  # noqa: F401
    from app.models.workspace import Workspace  # noqa: F401  
    from app.models.project import Project, ProjectGeneration, ProjectVersion  # noqa: F401
    from app.models.knowledge import KnowledgeItem  # noqa: F401

    logger.info(f"✅ Successfully imported {len(Base.metadata.tables)} tables")
    for table_name in Base.metadata.tables.keys():
        logger.info(f"  - {table_name}")

except ImportError as e:
    logger.error(f"❌ Failed to import models: {e}")
    raise
except Exception as e:
    logger.error(f"❌ Configuration error: {e}")
    raise

# this is the Alembic Config object
config = context.config

# IMPORTANT: Set the sqlalchemy.url from our app settings
# This fixes the KeyError: 'url' issue
config.set_main_option('sqlalchemy.url', settings.database_url)
logger.info(f"✅ Database URL set: {settings.database_url}")

# Interpret the config file for Python logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here for 'autogenerate' support
target_metadata = Base.metadata

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    logger.info(f"🔄 Running offline migrations with URL: {url}")
    
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()
        logger.info("✅ Offline migrations completed")

def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    
    # Test database connection first
    logger.info("🔄 Testing database connection...")
    try:
        test_engine = create_engine(settings.database_url)
        with test_engine.connect() as test_conn:
            # FIX: Use text() wrapper for raw SQL
            result = test_conn.execute(text("SELECT 1"))
            logger.info("✅ Database connection successful")
    except Exception as e:
        logger.error(f"❌ Database connection failed: {e}")
        logger.error(f"Database URL: {settings.database_url}")
        raise
    
    # Create engine from config but ensure URL is set
    configuration = config.get_section(config.config_ini_section)
    if configuration is None:
        configuration = {}
    configuration['sqlalchemy.url'] = settings.database_url
    
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        logger.info("🔄 Running online migrations...")
        context.configure(
            connection=connection, 
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()
            logger.info("✅ Online migrations completed successfully")

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()