"""
Configuration management for Vector Database API
Uses Pydantic BaseSettings for validation and type safety
"""

from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings with automatic validation.

    Loads from environment variables with sensible defaults.
    Supports .env file loading.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Environment
    environment: str = Field(default="development", description="Application environment")
    debug: bool = Field(default=True, description="Debug mode")

    # API Settings
    api_host: str = Field(default="0.0.0.0", description="API host address")
    api_port: int = Field(default=8000, ge=1, le=65535, description="API port")

    # CORS
    cors_origins: List[str] | str = Field(
        default=["*"],
        description="CORS allowed origins (comma-separated string or list)",
    )

    # Database
    database_path: str = Field(
        default="./data/vectordb.sqlite",
        description="Path to SQLite database file",
    )
    database_wal_mode: bool = Field(
        default=True,
        description="Enable SQLite WAL mode for better concurrency",
    )

    # Logging
    log_level: str = Field(
        default="INFO",
        description="Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)",
    )

    # Cohere API (for text-to-embedding conversion)
    # Required for text search endpoint
    cohere_api_key: str = Field(
        ...,
        description="Cohere API key for embedding generation (required)",
    )

    # LLM API (for RAG answer generation)
    # Configurable to work with any LLM provider
    # Examples:
    #   - Anthropic: https://api.anthropic.com/v1/messages
    #   - OpenAI: https://api.openai.com/v1/chat/completions
    #   - Local: http://localhost:11434/api/generate
    llm_api_url: str = Field(
        default="https://api.anthropic.com/v1/messages",
        description="LLM API endpoint URL",
    )
    llm_api_key: str = Field(
        default="",
        description="LLM API key (optional for some providers)",
    )
    llm_model: str = Field(
        default="claude-3-haiku-20240307",
        description="LLM model name",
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

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Validate log level is one of the allowed values."""
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        v_upper = v.upper()
        if v_upper not in allowed:
            raise ValueError(f"log_level must be one of {allowed}, got {v}")
        return v_upper


# Global settings instance
# Settings loads from environment variables (BaseSettings behavior)
# Pydantic mypy plugin handles validation
settings = Settings()
