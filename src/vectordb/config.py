"""
Configuration management for Vector Database API
Uses environment variables with sensible defaults
"""

import os
from typing import List


class Settings:
    """Application settings"""

    def __init__(self) -> None:
        # Environment
        self.environment: str = os.getenv("ENVIRONMENT", "development")
        self.debug: bool = os.getenv("DEBUG", "true").lower() == "true"

        # API Settings
        self.api_host: str = os.getenv("API_HOST", "0.0.0.0")
        self.api_port: int = int(os.getenv("API_PORT", "8000"))

        # CORS
        cors_origins_str = os.getenv("CORS_ORIGINS", "*")
        self.cors_origins: List[str] = (
            cors_origins_str.split(",") if cors_origins_str != "*" else ["*"]
        )

        # Database
        self.database_path: str = os.getenv("DATABASE_PATH", "./data/vectordb.sqlite")
        self.database_wal_mode: bool = os.getenv("DATABASE_WAL_MODE", "true").lower() == "true"

        # Logging
        self.log_level: str = os.getenv("LOG_LEVEL", "INFO")

        # Cohere API (for text-to-embedding conversion)
        # Required for text search endpoint
        # Set via environment variable (no default for security)
        cohere_key = os.getenv("COHERE_API_KEY")
        if not cohere_key:
            raise ValueError(
                "COHERE_API_KEY environment variable is required. "
                "Set it in your environment or K8s secret."
            )
        self.cohere_api_key: str = cohere_key

        # LLM API (for RAG answer generation)
        # Configurable to work with any LLM provider
        # Examples:
        #   - Anthropic: https://api.anthropic.com/v1/messages
        #   - OpenAI: https://api.openai.com/v1/chat/completions
        #   - Local: http://localhost:11434/api/generate
        self.llm_api_url: str = os.getenv("LLM_API_URL", "https://api.anthropic.com/v1/messages")
        self.llm_api_key: str = os.getenv("LLM_API_KEY", "")
        self.llm_model: str = os.getenv("LLM_MODEL", "claude-3-haiku-20240307")


# Global settings instance
settings = Settings()
