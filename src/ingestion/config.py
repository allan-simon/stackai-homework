"""
Configuration management for Ingestion Service
Uses Pydantic BaseSettings for validation and type safety
"""

from typing import List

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

    # CORS
    cors_origins: List[str] | str = Field(
        default=["*"],
        description="CORS allowed origins (comma-separated string or list)",
    )

    # Cohere API for embeddings
    cohere_api_key: str | None = Field(
        default=None,
        description="Cohere API key for embedding generation (optional, embeddings will be skipped if not provided)",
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

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: str | List[str]) -> List[str]:
        """Parse CORS origins from comma-separated string or list."""
        if isinstance(v, str):
            if v == "*":
                return ["*"]
            return [origin.strip() for origin in v.split(",")]
        return v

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
