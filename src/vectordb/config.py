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
        self.cohere_api_key: str = os.getenv(
            "COHERE_API_KEY", "pa6sRhnVAedMVClPAwoCvC1MjHKEwjtcGSTjWRMd"
        )


# Global settings instance
settings = Settings()
