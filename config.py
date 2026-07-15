"""
Configuration management for AI Sprint Nutrition Planner.

Loads environment variables and centralizes application settings.
Supports both local development (.env files) and cloud deployment (environment variables).
"""

import logging
import os

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

# Load environment variables from .env file (local development only)
load_dotenv()


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", alias="TELEGRAM_CHAT_ID")
    google_project_id: str = Field(default="", alias="GOOGLE_PROJECT_ID")
    google_application_credentials: str = Field(default="", alias="GOOGLE_APPLICATION_CREDENTIALS")
    api_secret_key: str = Field(default="", alias="API_SECRET_KEY")
    automation_secret: str = Field(default="", alias="AUTOMATION_SECRET")
    port: int = Field(default_factory=lambda: int(os.getenv("PORT", "8080")), alias="PORT")
    environment: str = Field(default="development", alias="ENVIRONMENT")

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"

    def __getattr__(self, item: str):
        """Allow backward-compatible uppercase environment-style attribute access."""
        if item.isupper():
            field_name = item.lower()
            if field_name in self.model_fields:
                return getattr(self, field_name)
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {item!r}")


settings = Settings()


# Convenience exports for backward compatibility
GEMINI_API_KEY = settings.gemini_api_key
TELEGRAM_BOT_TOKEN = settings.telegram_bot_token
TELEGRAM_CHAT_ID = settings.telegram_chat_id
GOOGLE_PROJECT_ID = settings.google_project_id
GOOGLE_APPLICATION_CREDENTIALS = settings.google_application_credentials
API_SECRET_KEY = settings.api_secret_key
AUTOMATION_SECRET = settings.automation_secret
PORT = settings.port
ENVIRONMENT = settings.environment

