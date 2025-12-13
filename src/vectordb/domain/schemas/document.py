"""Pydantic schemas for Document API validation."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DocumentBase(BaseModel):
    """Base schema with common document fields."""

    title: str = Field(..., min_length=1, max_length=500, description="Document title")
    content: str = Field(..., min_length=1, description="Full document content")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class DocumentCreate(DocumentBase):
    """Schema for creating a new document.

    Used to validate incoming POST requests to create a document.
    Must specify which library the document belongs to.
    """

    library_id: str = Field(..., description="Library ID this document belongs to (UUIDv7 format)")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "title": "Getting Started with FastAPI",
                "content": "FastAPI is a modern, fast (high-performance) web framework...",
                "metadata": {
                    "author": "John Doe",
                    "source_url": "https://example.com/blog/fastapi-intro",
                    "source_type": "blog_post",
                    "published_date": "2024-01-15",
                    "language": "en",
                    "tags": ["python", "fastapi", "tutorial"],
                    "word_count": 1250,
                },
            }
        }
    )


class DocumentUpdate(BaseModel):
    """Schema for updating an existing document.

    All fields are optional to support partial updates.
    Note: library_id cannot be changed after creation.
    """

    title: str | None = Field(None, min_length=1, max_length=500, description="Document title")
    content: str | None = Field(None, min_length=1, description="Full document content")
    metadata: dict[str, Any] | None = Field(None, description="Additional metadata")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "Updated title",
                "metadata": {"updated": True, "version": 2},
            }
        }
    )


class DocumentResponse(DocumentBase):
    """Schema for document responses.

    Returned by GET and POST endpoints. Includes system-generated fields
    like document_id, library_id, chunk_ids, and timestamps.
    """

    document_id: str = Field(..., description="Unique document identifier (UUIDv7 format)")
    library_id: str = Field(..., description="Library ID this document belongs to (UUIDv7 format)")
    chunk_ids: list[str] = Field(
        default_factory=list,
        description="List of chunk IDs belonging to this document (UUIDv7 format)",
    )
    created_at: datetime = Field(..., description="Document creation timestamp (UTC)")

    model_config = ConfigDict(
        from_attributes=True,  # Enable ORM mode for dataclass conversion
        json_schema_extra={
            "example": {
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "title": "Getting Started with FastAPI",
                "content": "FastAPI is a modern, fast (high-performance) web framework...",
                "metadata": {
                    "author": "John Doe",
                    "source_url": "https://example.com/blog/fastapi-intro",
                    "source_type": "blog_post",
                    "published_date": "2024-01-15",
                    "language": "en",
                    "tags": ["python", "fastapi", "tutorial"],
                    "word_count": 1250,
                },
                "chunk_ids": [
                    "019383e6-c9d4-7000-8000-111111111111",
                    "019383e6-c9d5-7000-8000-222222222222",
                ],
                "created_at": "2024-12-13T10:35:00Z",
            }
        },
    )
