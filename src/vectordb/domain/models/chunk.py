"""Chunk domain model."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid7

from ..types import ChunkId, DocumentId


@dataclass
class Chunk:
    """Domain model for a text chunk.

    A chunk is a piece of text with an associated embedding vector.
    It belongs to a document (which belongs to a library).

    Chunks now store character offsets relative to the document content
    instead of duplicating the content. This reduces storage and makes
    the document the single source of truth for content.
    """

    chunk_id: ChunkId
    document_id: DocumentId
    start_offset: int
    end_offset: int
    vector: list[float]
    metadata: dict[str, Any]
    content: str = ""  # Computed field, not stored in DB (backward compat)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        document_id: DocumentId,
        start_offset: int,
        end_offset: int,
        vector: list[float],
        metadata: dict[str, Any] | None = None,
    ) -> "Chunk":
        """Create a new chunk with generated UUID.

        Content is never stored in chunks - it's always extracted on-demand
        from the document using the provided offsets.

        Args:
            document_id: ID of the document this chunk belongs to
            start_offset: Start character position in document content
            end_offset: End character position in document content
            vector: Embedding vector for the chunk
            metadata: Additional metadata

        Returns:
            New Chunk instance with empty content (computed on-demand)
        """
        return cls(
            chunk_id=ChunkId(str(uuid7())),
            document_id=document_id,
            start_offset=start_offset,
            end_offset=end_offset,
            vector=vector,
            metadata=metadata or {},
            content="",  # Never stored, always computed from document
            created_at=datetime.now(UTC),
        )

    def get_vector_dimension(self) -> int:
        """Get the dimensionality of the vector.

        Returns:
            Vector dimension
        """
        return len(self.vector)

    def validate_vector_dimension(self, expected_dimension: int) -> bool:
        """Validate that vector has the expected dimension.

        Args:
            expected_dimension: Expected vector dimension

        Returns:
            True if dimension matches, False otherwise
        """
        return len(self.vector) == expected_dimension

    def validate_offsets(self) -> bool:
        """Validate that the chunk has valid offsets.

        Returns:
            True if valid, False otherwise
        """
        return self.start_offset >= 0 and self.end_offset > self.start_offset

    def get_content_length(self) -> int:
        """Get the length of the chunk content based on offsets.

        Returns:
            Length in characters
        """
        return self.end_offset - self.start_offset

    def validate_vector(self) -> bool:
        """Validate that the vector is non-empty and contains only floats.

        Returns:
            True if valid, False otherwise
        """
        if not self.vector:
            return False
        return all(isinstance(v, (int, float)) for v in self.vector)
