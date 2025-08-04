from pydantic_settings import BaseSettings
from typing import Optional
import logging

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    api_key: str = "dev-api-key-123"  # Default for development
    app_name: str = "Vibe Coder Backend"
    debug: bool = False
    
    secret_key: str = "QovLOgONBwAX3fgx02S8gg=="
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    
    database_url: Optional[str] = None
    redis_url: Optional[str] = None
    
    admin_username: str = "admin"
    admin_password: str = "password123"
    
    class Config:
        env_file = ".env"
        case_sensitive = False


settings = Settings()
