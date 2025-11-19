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

# Request validation constants
MAX_UPLOADED_FILE_SIZE_BYTES = 1024 * 1024  # 1MB limit for uploaded files
MAX_PROMPT_WORDS = 1000  # Maximum words allowed in prompts/content

# Git/GitHub Configuration Constants
GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_USERNAME = "vibesav"
GITHUB_REPO_PREFIX = "vibeprod-"
GITHUB_EMAIL = "vibe@sav.com"
GIT_USER_NAME = "vibesav"
GIT_USER_EMAIL = "vibe@sav.com"


# User and Project Quota Constants
MAX_PROJECTS_PER_USER = 20
MAX_REQUESTS_PER_PROJECT = 100

# SSE Streaming Constants
SSE_HEARTBEAT_INTERVAL = 5  # Heartbeat interval (seconds) - optimal for AI streaming reliability

#DEPLOYMENT CONSTANTS
VERCEL_TEAM_ID="savvibe"

# Deployment type constants
DEPLOYMENT_TYPE_SAV = "sav"
DEPLOYMENT_TYPE_EXTERNAL = "external"
DEPLOYMENT_TYPE_CASE = "case"

# Environment Constants
PRODUCTION_ENV = "prod"
