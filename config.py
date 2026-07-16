"""Configuration management for Puff Coach automation."""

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

    # Primary Puff variables
    puff_telegram_bot_token: str = Field(default="", alias="PUFF_TELEGRAM_BOT_TOKEN")
    puff_telegram_chat_id: str = Field(default="", alias="PUFF_TELEGRAM_CHAT_ID")
    puff_automation_key: str = Field(default="", alias="PUFF_AUTOMATION_KEY")

    # Temporary migration fallbacks
    old_telegram_bot_token: str = Field(default="", alias="OLD_TELEGRAM_BOT_TOKEN")
    old_telegram_chat_id: str = Field(default="", alias="OLD_TELEGRAM_CHAT_ID")
    automation_key: str = Field(default="", alias="AUTOMATION_KEY")

    google_project_id: str = Field(default="", alias="GOOGLE_PROJECT_ID")
    google_application_credentials: str = Field(default="", alias="GOOGLE_APPLICATION_CREDENTIALS")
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
TELEGRAM_BOT_TOKEN = settings.puff_telegram_bot_token or settings.old_telegram_bot_token
TELEGRAM_CHAT_ID = settings.puff_telegram_chat_id or settings.old_telegram_chat_id
GOOGLE_PROJECT_ID = settings.google_project_id
GOOGLE_APPLICATION_CREDENTIALS = settings.google_application_credentials
AUTOMATION_KEY = settings.puff_automation_key or settings.automation_key
PORT = settings.port
ENVIRONMENT = settings.environment

