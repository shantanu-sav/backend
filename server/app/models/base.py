"""
Base model for SQLAlchemy models.
This file defines the shared Base class that all models inherit from.
"""

from sqlalchemy.ext.declarative import declarative_base

# Create the base class - this will be shared across all models
Base = declarative_base()
