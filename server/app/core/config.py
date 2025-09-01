from pydantic_settings import BaseSettings
from pydantic import model_validator, Field
from typing import Optional
import logging
import os
from dotenv import load_dotenv
from app.utils.hashicorp_utils import get_hashicorp_oauth_token, get_environment_variables


# Define Vault initialization function
def initialize_vault_secrets():
    """
    Initialize HashiCorp Vault secrets based on environment
    This function sets environment variables with secrets from HashiCorp Vault
    """
    environment = os.environ.get("ENVIRONMENT", "local").lower()
    logging.info(f"Initializing secrets for environment: {environment}")
    
    # Skip vault initialization for local environment
    if environment == 'local':
        logging.info("Local environment: Using default configuration")
        return
    
    # For non-local environments, load secrets from Vault
    resources = ['sav']  # Define resources to load
    
    # Get HashiCorp auth token
    access_token = get_hashicorp_oauth_token()
    if not access_token:
        logging.warning("Failed to authenticate with Vault")
        return
        
    # Load secrets for each resource
    for resource in resources:
        try:
            # Add environment suffix (except for resources ending with '-all')
            resource_name = resource if resource.endswith('-all') else f'{resource}-{environment}'
            
            # Get secrets and set them as environment variables
            secrets = get_environment_variables(access_token, resource_name)
            if secrets:
                logging.info(f"Successfully loaded secrets for {resource_name}")
            else:
                logging.warning(f"No secrets found for {resource_name}")
                
        except Exception as e:
            logging.error(f"Error loading Vault secrets for {resource_name}: {str(e)}")

# Load environment variables from .env file
load_dotenv()

# Only initialize HashiCorp Vault secrets in non-local environments
environment = os.environ.get("ENVIRONMENT", "local").lower()
if environment != "local":
    # Initialize HashiCorp Vault secrets to load them into environment variables
    initialize_vault_secrets()
    print(f"Vault secrets initialized for environment: {environment}")
else:
    logging.info("Skipping vault secrets initialization in local environment")

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    # App Configuration
    app_name: str = Field("Vibe Coder Backend", env="APP_NAME")
    debug: bool = Field(False, env="DEBUG")

    # Security
    secret_key: Optional[str] = Field("default_secret_key_for_development_only", env="SECRET_KEY")
    algorithm: str = Field("HS256", env="ALGORITHM")
    access_token_expire_minutes: int = Field(30, env="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(7, env="REFRESH_TOKEN_EXPIRE_DAYS")

    # Admin Credentials
    admin_username: str = Field(..., env="ADMIN_USERNAME")
    admin_password: str = Field(..., env="ADMIN_PASSWORD")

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

    @model_validator(mode="after")
    def validate_and_log_services(self):
        available_services = []
        if self.openai_api_key:
            available_services.append("OpenAI")
        if self.anthropic_api_key:
            available_services.append("Anthropic Claude")
        if available_services:
            logger.info(f"Available AI services: {', '.join(available_services)}")
        else:
            logger.warning(
                "No AI API keys configured. AI generation features will not be available."
            )
        return self

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
