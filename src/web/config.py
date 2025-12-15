"""
Configuration management for Web Frontend
Uses Pydantic BaseSettings for validation and type safety
"""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WebSettings(BaseSettings):
    """
    Web frontend settings with automatic validation.

    Loads from environment variables with sensible defaults.
    Supports .env file loading.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # API Endpoints
    vectordb_url: str = Field(
        default="http://localhost:8000",
        description="Vector database API URL",
    )
    ingestion_api_url: str = Field(
        default="http://localhost:8000/ingest/api/v1",
        description="Ingestion service API URL",
    )

    # Temporal Configuration
    temporal_host: str = Field(
        default="localhost:7233",
        description="Temporal server host:port",
    )

    @field_validator("vectordb_url", "ingestion_api_url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        """Ensure URLs don't end with /."""
        return v.rstrip("/")


# Global settings instance
# Settings loads from environment variables (BaseSettings behavior)
# Pydantic mypy plugin handles validation
settings = WebSettings()
