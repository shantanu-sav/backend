"""
Shared constants for the application
"""
from pathlib import Path
import os

# Static files directory - use absolute path for Docker container
STATIC_FILES_PATH = Path("/app/app/static")

# Ensure the directory exists on import
try:
    STATIC_FILES_PATH.mkdir(parents=True, exist_ok=True)
except Exception:
    # Fallback for development environment
    STATIC_FILES_PATH = Path("app/static").resolve()
    STATIC_FILES_PATH.mkdir(parents=True, exist_ok=True)

# File processing constants
MAX_FILE_SIZE_BYTES = 50000  # 50KB limit for file content loading
ALLOWED_FILE_EXTENSIONS = ['.html', '.css', '.js', '.jsx', '.ts', '.tsx', '.json', '.md', '.txt', '.py']
EXCLUDED_DIRECTORIES = {'.git', 'node_modules', '__pycache__', '.next', 'dist', 'build', 'files'}  # Directories to exclude from file scanning

# Request validation constants
MAX_UPLOADED_FILE_SIZE_BYTES = 1024 * 1024  # 1MB limit for uploaded files
MAX_PROMPT_WORDS = 1000  # Maximum words allowed in prompts/content

# File content size limit for fetching from GitHub
FILE_CONTENT_SIZE_LIMIT = 1048576  # 1MB limit for file content fetching

# Git/GitHub Configuration Constants
GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_USERNAME = "vibesav"

# Dynamic repo prefix based on environment (aligned with config.py)
_environment = os.getenv("ENVIRONMENT", "local").lower()
if _environment == "prod":
    GITHUB_REPO_PREFIX = "vibeprod-"
elif _environment == "stag" or _environment == "staging":
    GITHUB_REPO_PREFIX = "vibestag-"
elif _environment == "dev" or _environment == "development":
    GITHUB_REPO_PREFIX = "vibedev-"
elif _environment == "local":
    GITHUB_REPO_PREFIX = "vibelocal-"  # Local development prefix

GITHUB_EMAIL = "vibe@sav.com"
GIT_USER_NAME = "vibesav"
GIT_USER_EMAIL = "vibe@sav.com"


# User and Project Quota Constants
MAX_PROJECTS_PER_USER = 20
MAX_REQUESTS_PER_PROJECT = 100

# SSE Streaming Constants
SSE_HEARTBEAT_INTERVAL = 5  # Heartbeat interval (seconds) - optimal for AI streaming reliability
SSE_BUFFER_ENABLED = True
USE_REFACTORED_STREAMING = True

# Redis Configuration Constants
# REDIS_HOST is loaded from config.py settings
REDIS_PORT = 6379
REDIS_DB = 0
REDIS_MAX_CONNECTIONS = 100
REDIS_DEFAULT_TTL = 3600
REDIS_CONNECTION_TIMEOUT = 5
REDIS_RETRY_ATTEMPTS = 3
REDIS_RETRY_DELAY = 0.1
REDIS_CLEANUP_INTERVAL = 300
REDIS_HEALTH_CHECK_INTERVAL = 60

#DEPLOYMENT CONSTANTS
VERCEL_TEAM_ID="savvibe"

# Deployment type constants
DEPLOYMENT_TYPE_SAV = "sav"
DEPLOYMENT_TYPE_EXTERNAL = "external"
DEPLOYMENT_TYPE_CASE = "case"

# Environment Constants
PRODUCTION_ENV = "prod"

# Supabase API Configuration
SUPABASE_BASE_URL = "https://api.supabase.com/v1"


if _environment == "prod":
    SUPABASE_BASE_NAME = "vibeprod-"
elif _environment == "stag" or _environment == "staging":
    SUPABASE_BASE_NAME = "vibestag-"
elif _environment == "dev" or _environment == "development":
    SUPABASE_BASE_NAME = "vibedev-"
elif _environment == "local":
    SUPABASE_BASE_NAME = "vibelocal-"  # Local development prefix



