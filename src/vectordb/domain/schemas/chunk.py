"""Pydantic schemas for Chunk API validation."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


class ChunkBase(BaseModel):
    """Base schema with common chunk fields.

    Chunks store character offsets into document content rather than duplicating
    the content. This reduces storage and makes documents the single source of truth.
    Content is extracted on-demand using offsets.
    """

    start_offset: int = Field(..., ge=0, description="Start character position in document")
    end_offset: int = Field(..., gt=0, description="End character position in document")
    vector: list[float] = Field(..., min_length=1, description="Embedding vector for the chunk")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")

    @field_validator("vector")
    @classmethod
    def validate_vector_values(cls, v: list[float]) -> list[float]:
        """Validate that all vector elements are numeric."""
        if not all(isinstance(x, (int, float)) for x in v):
            raise ValueError("Vector must contain only numeric values")
        return v

    @field_validator("end_offset")
    @classmethod
    def validate_offsets(cls, v: int, info: ValidationInfo) -> int:
        """Validate that end_offset > start_offset."""
        start_offset = info.data.get("start_offset")
        if start_offset is not None and v <= start_offset:
            raise ValueError("end_offset must be greater than start_offset")
        return v


class ChunkCreate(ChunkBase):
    """Schema for creating a new chunk.

    Used to validate incoming POST requests to create a chunk.
    The library ID and document ID are taken from the URL path parameters.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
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


class ChunkBatchReplace(BaseModel):
    """Schema for replacing all chunks in a document.

    Used for PUT /documents/{document_id}/chunks endpoint.
    Replaces all existing chunks with the provided list.
    Empty list will delete all chunks.
    """

    chunks: list[ChunkCreate] = Field(
        ..., description="List of chunks to replace existing chunks with"
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "chunks": [
                    {
                        "start_offset": 0,
                        "end_offset": 58,
                        "vector": [0.1, 0.2, 0.3],
                        "metadata": {"chunk_index": 0, "section_title": "Introduction"},
                    },
                    {
                        "start_offset": 58,
                        "end_offset": 120,
                        "vector": [0.4, 0.5, 0.6],
                        "metadata": {"chunk_index": 1, "section_title": "Getting Started"},
                    },
                ]
            }
        }
    )


class ChunkUpdate(BaseModel):
    """Schema for updating an existing chunk.

    All fields are optional to support partial updates.
    Note: document_id and library_id cannot be changed after creation.
    """

    content: str | None = Field(None, min_length=1, description="Text content of the chunk")
    vector: list[float] | None = Field(
        None, min_length=1, description="Embedding vector for the chunk"
    )
    metadata: dict[str, Any] | None = Field(None, description="Additional metadata")

    @field_validator("vector")
    @classmethod
    def validate_vector_values(cls, v: list[float] | None) -> list[float] | None:
        """Validate that all vector elements are numeric."""
        if v is not None and not all(isinstance(x, (int, float)) for x in v):
            raise ValueError("Vector must contain only numeric values")
        return v

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "content": "Updated chunk content",
                "metadata": {"updated": True, "version": 2},
            }
        }
    )


class ChunkResponse(ChunkBase):
    """Schema for chunk responses.

    Returned by GET and POST endpoints. Includes system-generated fields
    like chunk_id and timestamps. Content is extracted from document using
    offsets when the chunk is retrieved.
    """

    chunk_id: str = Field(..., description="Unique chunk identifier (UUIDv7 format)")
    document_id: str = Field(..., description="Document ID this chunk belongs to (UUIDv7 format)")
    created_at: datetime = Field(..., description="Chunk creation timestamp (UTC)")
    content: str = Field(..., description="Text content extracted from document using offsets")

    model_config = ConfigDict(
        from_attributes=True,  # Enable ORM mode for dataclass conversion
        json_schema_extra={
            "example": {
                "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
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

    # Override vector to allow empty list (for bandwidth optimization)
    vector: list[float] = Field(default_factory=list, description="Embedding vector for the chunk")
    score: float = Field(..., ge=0.0, le=1.0, description="Similarity score (0.0 to 1.0)")

    @field_validator("vector")
    @classmethod
    def validate_vector_values(cls, v: list[float]) -> list[float]:
        """Validate that all vector elements are numeric."""
        if v and not all(isinstance(x, (int, float)) for x in v):
            raise ValueError("Vector must contain only numeric values")
        return v

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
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
