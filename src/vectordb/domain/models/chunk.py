"""Chunk domain model."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid7

from ..types import ChunkId, DocumentId, LibraryId


@dataclass
class Chunk:
    """Domain model for a text chunk.

    A chunk is a piece of text with an associated embedding vector.
    It belongs to both a document and a library.
    """

    chunk_id: ChunkId
    document_id: DocumentId
    library_id: LibraryId
    content: str
    vector: list[float]
    metadata: dict[str, Any]
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        document_id: DocumentId,
        library_id: LibraryId,
        content: str,
        vector: list[float],
        metadata: dict[str, Any] | None = None,
    ) -> "Chunk":
        """Create a new chunk with generated UUID.

        Args:
            document_id: ID of the document this chunk belongs to
            library_id: ID of the library this chunk belongs to
            content: Text content of the chunk
            vector: Embedding vector for the chunk
            metadata: Additional metadata

        Returns:
            New Chunk instance
        """
        return cls(
            chunk_id=ChunkId(str(uuid7())),
            document_id=document_id,
            library_id=library_id,
            content=content,
            vector=vector,
            metadata=metadata or {},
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

    def validate_content(self) -> bool:
        """Validate that the chunk has content.

        Returns:
            True if valid, False otherwise
        """
        return bool(self.content and self.content.strip())

    def validate_vector(self) -> bool:
        """Validate that the vector is non-empty and contains only floats.

        Returns:
            True if valid, False otherwise
        """
        if not self.vector:
            return False
        return all(isinstance(v, (int, float)) for v in self.vector)
