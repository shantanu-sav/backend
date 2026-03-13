from pydantic_settings import BaseSettings
from pydantic import model_validator, Field
from typing import Optional, List
import logging
import os
from dotenv import load_dotenv
from app.utils.hashicorp_utils import get_hashicorp_oauth_token, get_hashicorp_variables
from app.core.constants import (
    GITHUB_USERNAME, GITHUB_REPO_PREFIX, GITHUB_EMAIL,
    GIT_USER_NAME, GIT_USER_EMAIL, VERCEL_TEAM_ID, PRODUCTION_ENV,
    service_env,
)
from app.core.logging_config import setup_logging



logger = logging.getLogger(__name__)
# Define Vault initialization function
def initialize_vault_secrets(environment):
    """
    Initialize HashiCorp Vault secrets based on environment
    This function sets environment variables with secrets from HashiCorp Vault
    """

    
    # For non-local environments, load secrets from Vault
    resources = ['sav']  # Define resources to load
    
    # Load secrets for each resource
    for resource in resources:
        try:
            # Get secrets and set them as environment variables
            secrets = get_hashicorp_variables(environment, services=resources)
            if secrets:
                jwt_secret = secrets[f'{resource}-{environment}'].get("JWT_SECRET_KEY")
                if jwt_secret:
                    os.environ["SECRET_KEY"] = jwt_secret
                else:
                    logging.warning("JWT_SECRET_KEY not found in Vault secrets")
                
                # Load domain service configuration
                domain_service_url = secrets[f'{resource}-{environment}'].get("DOMAIN_MICROSERVICE_URL")
                if domain_service_url:
                    os.environ["DOMAIN_MICROSERVICE_URL"] = domain_service_url
                else:
                    logging.warning("DOMAIN_MICROSERVICE_URL not found in Vault secrets")
                
                internal_api_key = secrets[f'{resource}-{environment}'].get("INTERNAL_API_KEY")
                if internal_api_key:
                    os.environ["INTERNAL_API_KEY"] = internal_api_key
                else:
                    logging.warning("INTERNAL_API_KEY not found in Vault secrets")
                
                logging.info(f"Successfully loaded secrets for {resource}")
            else:
                logging.warning(f"No secrets found for {resource}")
                
        except Exception as e:
            logging.error(f"Error loading Vault secrets for {resource}: {str(e)}")

# Load environment variables from .env file
load_dotenv(override=True)


# Only initialize HashiCorp Vault secrets in non-local environments
environment = os.environ.get("ENVIRONMENT", "local").lower()

if environment != "local":
    # Initialize HashiCorp Vault secrets to load them into environment variables
    logging.info(f"Vault secrets initializing for environment: {environment}")
    secrets = initialize_vault_secrets(environment)
    logging.info(f"Vault secrets initialized for environment: {environment}")
else:
    logging.info("Skipping vault secrets initialization in local environment")



class Settings(BaseSettings):
    # App Configuration
    app_name: str = Field("Vibe Coder Backend", env="APP_NAME")
    debug: bool = Field(False, env="DEBUG")

    # Security
    secret_key: str = Field(..., env="SECRET_KEY")
    algorithm: str = Field("HS256", env="ALGORITHM")
    access_token_expire_minutes: int = Field(30, env="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(7, env="REFRESH_TOKEN_EXPIRE_DAYS")

    # Legacy Admin Credentials (for backward compatibility)
    admin_username: str = Field(..., env="ADMIN_USERNAME")
    admin_password: str = Field(..., env="ADMIN_PASSWORD")
    
    # Federated Authentication (Optional for backward compatibility)
    parent_website_url: Optional[str] = Field(None, env="PARENT_WEBSITE_URL")
    parent_api_url: Optional[str] = Field(None, env="PARENT_API_URL")
    shared_auth_secret: Optional[str] = Field(None, env="SHARED_AUTH_SECRET")
    auth_method: str = Field("legacy", env="AUTH_METHOD")  # legacy, jwt, session, api
    
    # CORS settings for parent domain
    allowed_origins: List[str] = Field(
        default_factory=lambda: ["*"],  # Default to allow all, override in production
        env="ALLOWED_ORIGINS"
    )

    # Database Configuration
    database_url: str = Field(..., env="DATABASE_URL")
    
    # File Storage
    data_dir: str = Field("data", env="DATA_DIR")
    max_file_size: int = Field(10 * 1024 * 1024, env="MAX_FILE_SIZE")  # 10MB default
    
    # Database Connection Pool Settings (for PostgreSQL/MySQL)
    db_pool_size: int = Field(20, env="DB_POOL_SIZE")
    db_max_overflow: int = Field(30, env="DB_MAX_OVERFLOW")
    db_pool_timeout: int = Field(30, env="DB_POOL_TIMEOUT")
    db_pool_recycle: int = Field(3600, env="DB_POOL_RECYCLE")  # 1 hour
    db_pool_pre_ping: bool = Field(True, env="DB_POOL_PRE_PING")
    
    # Database Connection Settings
    db_connect_timeout: int = Field(10, env="DB_CONNECT_TIMEOUT")
    db_command_timeout: int = Field(30, env="DB_COMMAND_TIMEOUT")
    
    # Database Monitoring
    db_enable_query_logging: bool = Field(False, env="DB_ENABLE_QUERY_LOGGING")
    db_slow_query_threshold: float = Field(1.0, env="DB_SLOW_QUERY_THRESHOLD")  # seconds

    # Logging
    log_level: str = Field("INFO", env="LOG_LEVEL")
    log_path: str = Field("app/logs", env="LOG_PATH")

    # AI Model API Keys
    openai_api_key: Optional[str] = Field(None, env="OPENAI_API_KEY")
    anthropic_api_key: Optional[str] = Field(None, env="ANTHROPIC_API_KEY")

    # API limits
    max_prompt_length: int = Field(2000, env="MAX_PROMPT_LENGTH")

    # AI Model Configuration
    openai_temperature: float = Field(0.7, env="OPENAI_TEMPERATURE")
    openai_max_tokens: int = Field(30000, env="OPENAI_MAX_TOKENS")
    claude_max_tokens: int = Field(60000, env="CLAUDE_MAX_TOKENS")
    claude_temperature: float = Field(0.4, env="CLAUDE_TEMPERATURE")

    # Cloudinary Configuration
    cloudinary_cloud_name: str = Field(..., env="CLOUDINARY_CLOUD_NAME")
    cloudinary_api_key: str = Field(..., env="CLOUDINARY_API_KEY")
    cloudinary_api_secret: str = Field(..., env="CLOUDINARY_API_SECRET")
    # Domain Service Configuration
    domain_microservice_url: str = Field(..., env="DOMAIN_MICROSERVICE_URL")
    internal_api_key: str = Field(..., env="INTERNAL_API_KEY")

    # Neon Database Configuration
    neon_api_key: str = Field(..., env="NEON_API_KEY")
    neon_org_id: str = Field(..., env="NEON_ORG_ID")

    # Supabase Database Configuration
    supabase_api_key: str = Field(..., env="SUPABASE_API_KEY")
    supabase_org_id: str = Field(..., env="SUPABASE_ORG_ID")
    
    # Supabase Default Auth User Configuration
    supabase_default_user_email: str = Field(..., env="SUPABASE_DEFAULT_USER_EMAIL")
    supabase_default_user_password: str = Field(..., env="SUPABASE_DEFAULT_USER_PASSWORD")

    # Git/GitHub Configuration
    github_username: str = Field(GITHUB_USERNAME, env="GITHUB_USERNAME")
    repo_token: str = Field(..., env="REPO_TOKEN")  # Personal access token - load from environment
    github_repo_prefix: str = Field(GITHUB_REPO_PREFIX, env="GITHUB_REPO_PREFIX") 
    github_email: str = Field(GITHUB_EMAIL, env="GITHUB_EMAIL")
    
    # Git user configuration for commits
    git_user_name: str = Field(GIT_USER_NAME, env="GIT_USER_NAME")
    git_user_email: str = Field(GIT_USER_EMAIL, env="GIT_USER_EMAIL")

    #vercel configuration
    vercel_token: str = Field(..., env="VERCEL_TOKEN")
    vercel_team_id: str = Field(VERCEL_TEAM_ID, env="VERCEL_TEAM_ID")

    # E2B Sandbox Configuration (Frontend Agent)
    e2b_api_key: str = Field(..., env="E2B_API_KEY")

    # Fly.io Configuration
    fly_api_token: Optional[str] = Field(None, env="FLY_API_TOKEN")

    # Redis Configuration
    redis_host: str = Field(..., env="REDIS_HOST")
    redis_url: str = Field(..., env="REDIS_URL")

    # Supervisor Configuration
    supervisor_username: str = Field(..., env="SUPERVISOR_USERNAME")
    supervisor_password: str = Field(..., env="SUPERVISOR_PASSWORD")
    supabase_pool_size: int = Field(10, env="SUPABASE_POOL_SIZE")
    
    # Environment and docs access control  
    environment: str = environment
    
    # Service naming environment (Supabase, Fly, Vercel, GitHub)
    service_env: str = service_env         # Single env for all service naming

settings = Settings()


def get_docs_config():
    """Configure documentation URLs based on environment."""
    if settings.environment.lower() == PRODUCTION_ENV:
        # Completely disable docs in production
        return {
            "docs_url": None,
            "redoc_url": None,
            "openapi_url": None
        }
    else:
        # Enable docs for dev environments (will be IP-restricted via middleware)
        return {
            "docs_url": "/docs",
            "redoc_url": "/redoc",
            "openapi_url": "/openapi.json"
        }
    
# First thing in the app
setup_logging(
    log_level=settings.log_level,
    log_dir=settings.log_path,
    dev_mode=os.getenv("ENVIRONMENT") == "development"
)

print("=" * 100)
print("ALL SETTINGS:")
print("=" * 100)

for field_name, field_info in settings.__fields__.items():
    value = getattr(settings, field_name)
    # Mask sensitive fields
    display_value = value
    print(f"{field_name}: {display_value}")

print("=" * 100)