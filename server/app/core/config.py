from pydantic_settings import BaseSettings
from pydantic import model_validator, Field
from typing import Optional
import logging
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    # App Configuration
    app_name: str = Field("Vibe Coder Backend", env="APP_NAME")
    debug: bool = Field(False, env="DEBUG")
    
    # Security
    secret_key: str = Field(..., env="SECRET_KEY")
    algorithm: str = Field("HS256", env="ALGORITHM")
    access_token_expire_minutes: int = Field(30, env="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(7, env="REFRESH_TOKEN_EXPIRE_DAYS")
    
    # Admin Credentials
    admin_username: str = Field(..., env="ADMIN_USERNAME")
    admin_password: str = Field(..., env="ADMIN_PASSWORD")
    
    # Logging
    log_level: str = Field("INFO", env="LOG_LEVEL")
    
    # AI Model API Keys
    google_api_key: Optional[str] = Field(None, env="GOOGLE_API_KEY")
    openai_api_key: Optional[str] = Field(None, env="OPENAI_API_KEY")
    anthropic_api_key: Optional[str] = Field(None, env="ANTHROPIC_API_KEY")
    
    @model_validator(mode='after')
    def validate_and_log_services(self):
        # Log available AI services
        available_services = []
        if self.google_api_key:
            available_services.append("Google Gemini")
        if self.openai_api_key:
            available_services.append("OpenAI")
        if self.anthropic_api_key:
            available_services.append("Anthropic Claude")
        
        if available_services:
            logger.info(f"Available AI services: {', '.join(available_services)}")
        else:
            logger.warning("No AI API keys configured. AI generation features will not be available.")
        
        return self
    
    class Config:
        env_file = ".env"
        extra = "ignore"  # Ignore extra fields to prevent validation errors


settings = Settings()