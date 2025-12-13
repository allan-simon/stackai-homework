"""Pydantic schemas for Chunk API validation."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChunkBase(BaseModel):
    """Base schema with common chunk fields."""

    content: str = Field(..., min_length=1, description="Text content of the chunk")
    vector: list[float] = Field(..., min_length=1, description="Embedding vector for the chunk")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")

    @field_validator("vector")
    @classmethod
    def validate_vector_values(cls, v: list[float]) -> list[float]:
        """Validate that all vector elements are numeric."""
        if not all(isinstance(x, (int, float)) for x in v):
            raise ValueError("Vector must contain only numeric values")
        return v


class ChunkCreate(ChunkBase):
    """Schema for creating a new chunk.

    Used to validate incoming POST requests to create a chunk.
    Must specify both the document and library the chunk belongs to.
    """

    document_id: str = Field(..., description="Document ID this chunk belongs to (UUIDv7 format)")
    library_id: str = Field(..., description="Library ID this chunk belongs to (UUIDv7 format)")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "content": "FastAPI is a modern, fast (high-performance) web framework",
                "vector": [0.1, 0.2, 0.3],  # Simplified for example
                "metadata": {
                    "chunk_index": 0,
                    "start_char": 0,
                    "end_char": 58,
                    "section_title": "Introduction",
                    "page_number": 1,
                    "token_count": 12,
                },
            }
        }
    )


class ChunkResponse(ChunkBase):
    """Schema for chunk responses.

    Returned by GET and POST endpoints. Includes system-generated fields
    like chunk_id and timestamps.
    """

    chunk_id: str = Field(..., description="Unique chunk identifier (UUIDv7 format)")
    document_id: str = Field(..., description="Document ID this chunk belongs to (UUIDv7 format)")
    library_id: str = Field(..., description="Library ID this chunk belongs to (UUIDv7 format)")
    created_at: datetime = Field(..., description="Chunk creation timestamp (UTC)")

    model_config = ConfigDict(
        from_attributes=True,  # Enable ORM mode for dataclass conversion
        json_schema_extra={
            "example": {
                "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "content": "FastAPI is a modern, fast (high-performance) web framework",
                "vector": [0.1, 0.2, 0.3],  # Simplified for example
                "metadata": {
                    "chunk_index": 0,
                    "start_char": 0,
                    "end_char": 58,
                    "section_title": "Introduction",
                    "page_number": 1,
                    "token_count": 12,
                },
                "created_at": "2024-12-13T10:35:30Z",
            }
        },
    )


class ChunkWithScore(ChunkResponse):
    """Schema for chunk with similarity score.

    Used in search results to include the similarity score alongside
    the chunk data.
    """

    score: float = Field(..., ge=0.0, le=1.0, description="Similarity score (0.0 to 1.0)")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "content": "FastAPI is a modern, fast (high-performance) web framework",
                "vector": [0.1, 0.2, 0.3],
                "metadata": {
                    "chunk_index": 0,
                    "section_title": "Introduction",
                    "page_number": 1,
                },
                "created_at": "2024-12-13T10:35:30Z",
                "score": 0.95,
            }
        }
    )
