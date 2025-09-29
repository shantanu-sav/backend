"""
Production-ready database configuration with connection pooling
"""
from sqlalchemy import create_engine, MetaData, event
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool, StaticPool, NullPool
from sqlalchemy.engine import Engine
from sqlalchemy import text
import logging
import os
import time
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Import settings from config
try:
    from app.core.config import settings
    DATABASE_URL = settings.database_url
    DEBUG = settings.debug
except ImportError:
    # Fallback for direct usage
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./vibe_coder.db")
    DEBUG = os.getenv("DEBUG", "false").lower() == "true"

def create_database_engine(database_url: str, debug: bool = False) -> Engine:
    """
    Create a production-ready database engine with appropriate connection pooling
    """
    parsed_url = urlparse(database_url)
    
    # Get configuration settings
    try:
        from app.core.config import settings
        pool_size = settings.db_pool_size
        max_overflow = settings.db_max_overflow
        pool_timeout = settings.db_pool_timeout
        pool_recycle = settings.db_pool_recycle
        pool_pre_ping = settings.db_pool_pre_ping
        connect_timeout = settings.db_connect_timeout
        enable_query_logging = settings.db_enable_query_logging
        slow_query_threshold = settings.db_slow_query_threshold
    except (ImportError, AttributeError):
        # Fallback values
        pool_size = 20
        max_overflow = 30
        pool_timeout = 30
        pool_recycle = 3600
        pool_pre_ping = True
        connect_timeout = 10
        enable_query_logging = False
        slow_query_threshold = 1.0
    
    # SQLite configuration (development)
    if database_url.startswith("sqlite"):
        logger.info("Configuring SQLite database for development")
        engine = create_engine(
            database_url,
            connect_args={
                "check_same_thread": False,
                "timeout": 20,  # 20 second timeout for SQLite operations
            },
            poolclass=StaticPool,
            pool_pre_ping=pool_pre_ping,
            echo=False,
            # SQLite specific optimizations
            execution_options={
                "isolation_level": "AUTOCOMMIT"
            }
        )
        
        # Enable SQLite optimizations
        @event.listens_for(engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            # Enable WAL mode for better concurrency
            cursor.execute("PRAGMA journal_mode=WAL")
            # Increase cache size (negative = KB, positive = pages)
            cursor.execute("PRAGMA cache_size=-64000")  # 64MB cache
            # Enable foreign key constraints
            cursor.execute("PRAGMA foreign_keys=ON")
            # Set synchronous mode for better performance
            cursor.execute("PRAGMA synchronous=NORMAL")
            # Optimize temp store
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.close()
            
    # PostgreSQL configuration (production)
    elif database_url.startswith("postgresql"):
        logger.info(f"Configuring PostgreSQL database with pool_size={pool_size}, max_overflow={max_overflow}")
        engine = create_engine(
            database_url,
            poolclass=QueuePool,
            # Connection pool settings from config
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_recycle=pool_recycle,
            pool_pre_ping=pool_pre_ping,
            # Performance settings
            echo=False,
            echo_pool=debug,
            # Connection arguments
            connect_args={
                "options": "-c timezone=utc",
                "application_name": "vibe_coder_backend",
                "connect_timeout": connect_timeout,
            },
            # Execution options
            execution_options={
                "isolation_level": "READ_COMMITTED"
            }
        )
        
    # MySQL configuration (alternative production option)
    elif database_url.startswith("mysql"):
        logger.info(f"Configuring MySQL database with pool_size={pool_size}, max_overflow={max_overflow}")
        engine = create_engine(
            database_url,
            poolclass=QueuePool,
            # Connection pool settings from config
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_recycle=pool_recycle,
            pool_pre_ping=pool_pre_ping,
            # Performance settings
            echo=debug or enable_query_logging,
            echo_pool=debug,
            # MySQL specific connection arguments
            connect_args={
                "charset": "utf8mb4",
                "autocommit": True,
                "connect_timeout": connect_timeout,
            }
        )
        
    else:
        # Generic configuration with basic pooling
        logger.warning(f"Unknown database type for URL: {database_url}, using generic configuration")
        engine = create_engine(
            database_url,
            poolclass=QueuePool if not database_url.startswith("sqlite") else StaticPool,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_pre_ping=pool_pre_ping,
            echo=debug or enable_query_logging
        )
    
    # Add slow query logging if enabled
    if enable_query_logging and slow_query_threshold > 0:
        @event.listens_for(engine, "before_cursor_execute")
        def receive_before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
            context._query_start_time = time.time()

        @event.listens_for(engine, "after_cursor_execute")
        def receive_after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
            total = time.time() - context._query_start_time
            if total > slow_query_threshold:
                logger.warning(f"Slow query detected ({total:.2f}s): {statement[:200]}...")
    
    return engine

# Create the engine with production-ready configuration
engine = create_database_engine(DATABASE_URL, DEBUG)

# Configure session factory with optimized settings
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    # Optimize session configuration
    expire_on_commit=False,  # Keep objects accessible after commit
)

# Convention for naming constraints
convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s"
}

metadata = MetaData(naming_convention=convention)
Base = declarative_base(metadata=metadata)

# Connection monitoring and health checks
def get_db_health() -> dict:
    """
    Get database health information including connection pool status
    """
    try:
        pool = engine.pool
        
        # Handle different pool types
        if hasattr(pool, 'size'):  # QueuePool (PostgreSQL/MySQL)
            return {
                "status": "healthy",
                "pool_type": pool.__class__.__name__,
                "pool_size": pool.size(),
                "checked_in": pool.checkedin(),
                "checked_out": pool.checkedout(),
                "overflow": pool.overflow(),
                "total_connections": pool.size() + pool.overflow(),
            }
        else:  # StaticPool (SQLite) or other pool types
            return {
                "status": "healthy",
                "pool_type": pool.__class__.__name__,
                "pool_info": "Single connection pool (SQLite)",
                "database_type": "sqlite" if DATABASE_URL.startswith("sqlite") else "other"
            }
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return {
            "status": "unhealthy",
            "error": str(e)
        }

def get_db_stats() -> dict:
    """
    Get detailed database statistics
    """
    try:
        from sqlalchemy import text
        with engine.connect() as conn:
            # Test connection
            result = conn.execute(text("SELECT 1")).fetchone()
            
        pool_stats = get_db_health()
        
        return {
            "connection_test": "passed" if result else "failed",
            "database_url": DATABASE_URL.split('@')[-1] if '@' in DATABASE_URL else DATABASE_URL.split('/')[-1],
            "engine_name": engine.name,
            "pool_class": engine.pool.__class__.__name__,
            **pool_stats
        }
    except Exception as e:
        logger.error(f"Database stats collection failed: {e}")
        return {
            "connection_test": "failed",
            "error": str(e)
        }

class ResilientSession:
    """
    Session wrapper that auto-recovers from connection issues
    """
    def __init__(self):
        self._session = None
        self._create_session()
    
    def _create_session(self):
        """Create fresh session"""
        if self._session:
            try:
                self._session.close()
            except:
                pass
        self._session = SessionLocal()
        
    def _ensure_connection(self):
        """Test and recover connection if needed"""
        try:
            self._session.execute(text("SELECT 1"))
        except Exception as e:
            logger.warning(f"Session expired, recovering: {type(e).__name__}")
            self._create_session()
            self._session.execute(text("SELECT 1"))  # Test recovery
    
    def execute(self, *args, **kwargs):
        """Execute with auto-recovery"""
        self._ensure_connection()
        return self._session.execute(*args, **kwargs)
    
    def query(self, *args, **kwargs):
        """Query with auto-recovery"""
        self._ensure_connection()
        return self._session.query(*args, **kwargs)
    
    def add(self, *args, **kwargs):
        """Add with auto-recovery"""
        self._ensure_connection()
        return self._session.add(*args, **kwargs)
    
    def commit(self):
        """Commit with auto-recovery"""
        self._ensure_connection()
        return self._session.commit()
    
    def rollback(self):
        """Rollback (no recovery needed)"""
        try:
            return self._session.rollback()
        except:
            # If rollback fails, create fresh session
            self._create_session()
    
    def close(self):
        """Close session"""
        if self._session:
            try:
                self._session.close()
            except:
                pass
    
    def __getattr__(self, name):
        """Proxy other session methods with auto-recovery"""
        self._ensure_connection()
        return getattr(self._session, name)

# Resilient database session dependency  
def get_db():
    """
    Database session dependency with automatic recovery throughout the request lifecycle
    """
    resilient_db = ResilientSession()
    try:
        yield resilient_db
    except Exception as e:
        logger.error(f"Database operation failed: {e}")
        resilient_db.rollback()
        raise
    finally:
        resilient_db.close()

# Context manager for database operations
class DatabaseSession:
    """
    Context manager for database operations with automatic error handling
    """
    def __enter__(self):
        self.db = SessionLocal()
        return self.db
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.db.rollback()
            logger.error(f"Database transaction failed: {exc_val}")
        else:
            self.db.commit()
        self.db.close()

# Async support for future expansion
async def get_async_db():
    """
    Future async database session support
    Note: Requires asyncpg and sqlalchemy[asyncio] for PostgreSQL
    """
    # This would be implemented with AsyncSession when needed
    pass

# Database initialization and cleanup
def init_db():
    """
    Initialize database tables
    """
    try:
        # Import all models to ensure they're registered
        from app.models.base import Base
        
        # Create tables
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables initialized successfully")
        
        # Log connection pool status
        pool_status = get_db_health()
        logger.info(f"Database connection pool initialized: {pool_status}")
        
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise

def close_db():
    """
    Clean shutdown of database connections
    """
    try:
        engine.dispose()
        logger.info("Database connections closed successfully")
    except Exception as e:
        logger.error(f"Error closing database connections: {e}")

# Event listeners for monitoring
@event.listens_for(engine, "connect")
def on_connect(dbapi_connection, connection_record):
    """Log new database connections"""
    logger.debug("New database connection established")

@event.listens_for(engine, "checkout")
def on_checkout(dbapi_connection, connection_record, connection_proxy):
    """Log connection checkout from pool"""
    logger.debug("Connection checked out from pool")

@event.listens_for(engine, "checkin")
def on_checkin(dbapi_connection, connection_record):
    """Log connection checkin to pool"""
    logger.debug("Connection checked in to pool")
