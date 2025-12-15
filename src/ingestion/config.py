"""
Configuration management for Ingestion Service
Uses Pydantic BaseSettings for validation and type safety
"""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestionSettings(BaseSettings):
    """
    Ingestion service settings with automatic validation.

    Loads from environment variables with sensible defaults.
    Supports .env file loading.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Cohere API for embeddings
    cohere_api_key: str = Field(
        ...,
        description="Cohere API key for embedding generation (required)",
    )

    # AWS S3 Configuration
    aws_s3_bucket: str | None = Field(
        default=None,
        description="S3 bucket name for document storage (optional, uses local storage if not set)",
    )
    aws_s3_prefix: str = Field(
        default="uploads/",
        description="S3 key prefix for uploaded files",
    )
    aws_endpoint_url: str | None = Field(
        default=None,
        description="Custom S3 endpoint URL (for MinIO/LocalStack)",
    )

    # Temporal Configuration
    temporal_host: str = Field(
        default="localhost:7233",
        description="Temporal server host:port",
    )

    @field_validator("aws_s3_prefix")
    @classmethod
    def validate_s3_prefix(cls, v: str) -> str:
        """Ensure S3 prefix ends with /."""
        if v and not v.endswith("/"):
            return v + "/"
        return v


# Global settings instance
# Settings loads from environment variables (BaseSettings behavior)
# Pydantic mypy plugin handles validation
settings = IngestionSettings()
