"""Pydantic schemas for Library API validation."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LibraryBase(BaseModel):
    """Base schema with common library fields."""

    name: str = Field(..., min_length=1, max_length=255, description="Library name")
    description: str = Field(..., description="Library description")
    vector_dimension: int = Field(
        ..., gt=0, description="Vector dimensionality (e.g., 384, 768, 1536)"
    )
    index_type: str = Field(
        default="flat",
        pattern="^(flat|ivf|hnsw)$",
        description="Index type: flat, ivf, or hnsw",
    )
    index_config: dict[str, Any] = Field(
        default_factory=dict, description="Index-specific configuration"
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class LibraryCreate(LibraryBase):
    """Schema for creating a new library.

    Used to validate incoming POST requests to create a library.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "my-embeddings",
                "description": "Collection of product embeddings",
                "vector_dimension": 768,
                "index_type": "hnsw",
                "index_config": {"M": 16, "ef_construction": 200},
                "metadata": {
                    "embedding_model": "text-embedding-3-small",
                    "provider": "openai",
                    "model_version": "v3",
                    "cost_per_1k_tokens": 0.00002,
                    "use_case": "product_search",
                },
            }
        }
    )


class LibraryUpdate(BaseModel):
    """Schema for updating an existing library.

    All fields are optional to support partial updates.
    """

    name: str | None = Field(None, min_length=1, max_length=255, description="Library name")
    description: str | None = Field(None, description="Library description")
    metadata: dict[str, Any] | None = Field(None, description="Additional metadata")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "updated-library-name",
                "description": "Updated description",
                "metadata": {"updated": True},
            }
        }
    )


class LibraryResponse(LibraryBase):
    """Schema for library responses.

    Returned by GET and POST endpoints. Includes system-generated fields
    like library_id, counts, and timestamps.
    """

    library_id: str = Field(..., description="Unique library identifier (UUIDv7 format)")
    document_count: int = Field(default=0, ge=0, description="Number of documents in library")
    chunk_count: int = Field(default=0, ge=0, description="Number of chunks in library")
    created_at: datetime = Field(..., description="Library creation timestamp (UTC)")

    model_config = ConfigDict(
        from_attributes=True,  # Enable ORM mode for dataclass conversion
        json_schema_extra={
            "example": {
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "name": "my-embeddings",
                "description": "Collection of product embeddings",
                "vector_dimension": 768,
                "index_type": "hnsw",
                "index_config": {"M": 16, "ef_construction": 200},
                "metadata": {
                    "embedding_model": "text-embedding-3-small",
                    "provider": "openai",
                    "model_version": "v3",
                    "cost_per_1k_tokens": 0.00002,
                    "use_case": "product_search",
                },
                "document_count": 42,
                "chunk_count": 156,
                "created_at": "2024-12-13T10:30:00Z",
            }
        },
    )
