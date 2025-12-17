"""
Configuration management for Vector Database API
Uses Pydantic BaseSettings for validation and type safety
"""

from typing import List

from pydantic import Field, ValidationInfo, field_validator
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

    # Temporal Configuration
    temporal_host: str = Field(
        default="localhost:7233",
        description="Temporal server host:port",
    )

    # Raft Cluster Configuration
    raft_enabled: bool = Field(
        default=False,
        description="Enable Raft consensus clustering",
    )
    raft_node_id: str | None = Field(
        default=None,
        description="This node's ID (required if raft_enabled=true)",
    )
    raft_peers: str | None = Field(
        default=None,
        description="Comma-separated list of nodes: node-id=host:port (Kubernetes format, preferred)",
    )
    raft_nodes: str = Field(
        default="node-1@localhost:9001,node-2@localhost:9002,node-3@localhost:9003",
        description="Comma-separated list of nodes: node-id@host:port (legacy format)",
    )
    raft_election_timeout_min_ms: int = Field(
        default=150,
        ge=50,
        le=10000,
        description="Minimum election timeout in milliseconds",
    )
    raft_election_timeout_max_ms: int = Field(
        default=300,
        ge=100,
        le=20000,
        description="Maximum election timeout in milliseconds",
    )
    raft_heartbeat_interval_ms: int = Field(
        default=50,
        ge=10,
        le=500,
        description="Heartbeat interval in milliseconds (must be < election timeout)",
    )

    # Cohere API (for text-to-embedding conversion)
    # Required for text search endpoint
    cohere_api_key: str = Field(
        default="test-cohere-api-key",
        description="Cohere API key for embedding generation (use 'test-cohere-api-key' for testing)",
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
        default="test-llm-api-key",
        description="LLM API key (use 'test-llm-api-key' for testing)",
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

    @field_validator("raft_node_id")
    @classmethod
    def validate_raft_node_id(cls, v: str | None, info: ValidationInfo) -> str | None:
        """Validate that raft_node_id is set when raft is enabled."""
        # Note: info.data contains already-validated fields
        raft_enabled = info.data.get("raft_enabled", False)
        if raft_enabled and not v:
            raise ValueError("raft_node_id is required when raft_enabled=true")
        return v

    @field_validator("raft_election_timeout_max_ms")
    @classmethod
    def validate_election_timeout_max(cls, v: int, info: ValidationInfo) -> int:
        """Validate that max election timeout > min election timeout."""
        min_timeout = info.data.get("raft_election_timeout_min_ms", 150)
        if v <= min_timeout:
            raise ValueError(
                f"raft_election_timeout_max_ms ({v}) must be greater than "
                f"raft_election_timeout_min_ms ({min_timeout})"
            )
        return v

    @field_validator("raft_heartbeat_interval_ms")
    @classmethod
    def validate_heartbeat_interval(cls, v: int, info: ValidationInfo) -> int:
        """Validate that heartbeat interval < election timeout."""
        min_timeout = info.data.get("raft_election_timeout_min_ms", 150)
        if v >= min_timeout:
            raise ValueError(
                f"raft_heartbeat_interval_ms ({v}) must be less than "
                f"raft_election_timeout_min_ms ({min_timeout})"
            )
        return v


# Global settings instance
# Settings loads from environment variables (BaseSettings behavior)
# Pydantic mypy plugin handles validation
settings = Settings()
