from pydantic_settings import BaseSettings
from pydantic import model_validator, Field
from typing import Optional, List
import logging
import os
from dotenv import load_dotenv
from app.utils.hashicorp_utils import get_hashicorp_oauth_token, get_hashicorp_variables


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
    admin_username: str = Field("admin", env="ADMIN_USERNAME")
    admin_password: str = Field("password123", env="ADMIN_PASSWORD")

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
    database_url: str = Field("sqlite:///./vibe_coder.db", env="DATABASE_URL")
    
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
    cloudinary_cloud_name: Optional[str] = Field(None, env="CLOUDINARY_CLOUD_NAME")
    cloudinary_api_key: Optional[str] = Field(None, env="CLOUDINARY_API_KEY")
    cloudinary_api_secret: Optional[str] = Field(None, env="CLOUDINARY_API_SECRET")

    @model_validator(mode="after")
    def validate_and_log_services(self):
        available_services = []
        if self.openai_api_key:
            available_services.append("OpenAI")
        if self.anthropic_api_key:
            available_services.append("Anthropic Claude")
        if self.cloudinary_cloud_name and self.cloudinary_api_key and self.cloudinary_api_secret:
            available_services.append("Cloudinary")
        if available_services:
            logger.info(f"Available AI services: {', '.join(available_services)}")
        else:
            logger.warning(
                "No AI API keys configured. AI generation features will not be available."
            )
        
        # Check authentication configuration
        if self.auth_method != "legacy":
            if not self.parent_website_url or not self.parent_api_url:
                logger.warning(
                    f"Federated auth method '{self.auth_method}' selected but parent URLs not configured. "
                    "Falling back to legacy authentication."
                )
                self.auth_method = "legacy"
            else:
                logger.info(f"Federated authentication configured: {self.auth_method}")
        else:
            logger.info("Using legacy JWT authentication")
        
        return self
    
    @property
    def is_federated_auth(self) -> bool:
        """Check if federated authentication is enabled and properly configured"""
        return (
            self.auth_method != "legacy" and 
            self.parent_website_url and 
            self.parent_api_url
        )

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
print ("----"*100, os.environ.get("SECRET_KEY"))