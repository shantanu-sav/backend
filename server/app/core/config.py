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
    app_name: str = Field(default="Vibe Coder Backend")
    debug: bool = Field(default=False)
    
    # Security
    secret_key: str = Field(...)
    algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=30)
    refresh_token_expire_days: int = Field(default=7)
    
    # Admin Credentials
    admin_username: str = Field(...)
    admin_password: str = Field(...)
    
    # Logging
    log_level: str = Field(default="INFO")
    
    # AI Model API Keys
    google_api_key: Optional[str] = Field(default=None)
    openai_api_key: Optional[str] = Field(default=None)
    anthropic_api_key: Optional[str] = Field(default=None)
    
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
    
    model_config = {
        "env_file": ".env",
        "extra": "ignore"
    }


settings = Settings()