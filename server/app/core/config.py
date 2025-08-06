from pydantic_settings import BaseSettings
from pydantic import model_validator, Field
from typing import Optional
import logging
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    app_name: str = os.getenv("APP_NAME", "Vibe Coder Backend")
    debug: bool = os.getenv("DEBUG", "false").lower() == "true"
    
    secret_key: str = os.getenv("SECRET_KEY", "")
    algorithm: str = os.getenv("ALGORITHM", "HS256")
    access_token_expire_minutes: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
    refresh_token_expire_days: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
    
    
    admin_username: str = os.getenv("ADMIN_USERNAME", "")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "")
    
    log_level: str = Field("INFO", env="LOG_LEVEL")
    
    # AI Model API Keys
    google_api_key: Optional[str] = Field(None, env="GOOGLE_API_KEY")
    openai_api_key: Optional[str] = Field(None, env="OPENAI_API_KEY")
    anthropic_api_key: Optional[str] = Field(None, env="ANTHROPIC_API_KEY")
    
    @model_validator(mode='after')
    def validate_required_fields(self):
        # Validate required environment variables
        if not self.secret_key:
            raise ValueError("SECRET_KEY environment variable is required")
        if not self.admin_username:
            raise ValueError("ADMIN_USERNAME environment variable is required")
        if not self.admin_password:
            raise ValueError("ADMIN_PASSWORD environment variable is required")
        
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
        case_sensitive = False
        extra = "ignore"  # Ignore extra fields instead of forbidding them


settings = Settings()
