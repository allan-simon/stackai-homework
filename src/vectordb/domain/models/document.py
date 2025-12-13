"""Document domain model."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List
from uuid import uuid7  # type: ignore[attr-defined]  # uuid7 added in Python 3.13+


@dataclass
class Document:
    """Domain model for a document.

    A document represents a text document that can be chunked and embedded.
    It belongs to a library and contains one or more chunks.
    """

    document_id: str
    library_id: str
    title: str
    content: str
    metadata: Dict[str, Any]
    chunk_ids: List[str]
    created_at: datetime = field(default_factory=datetime.utcnow)

    @classmethod
    def create(
        cls,
        library_id: str,
        title: str,
        content: str,
        metadata: Dict[str, Any] | None = None,
    ) -> "Document":
        """Create a new document with generated UUID.

        Args:
            library_id: ID of the library this document belongs to
            title: Document title
            content: Full document content
            metadata: Additional metadata

        Returns:
            New Document instance
        """
        return cls(
            document_id=str(uuid7()),
            library_id=library_id,
            title=title,
            content=content,
            metadata=metadata or {},
            chunk_ids=[],
            created_at=datetime.utcnow(),
        )

    def add_chunk(self, chunk_id: str) -> None:
        """Add a chunk ID to this document.

        Args:
            chunk_id: ID of the chunk to add
        """
        if chunk_id not in self.chunk_ids:
            self.chunk_ids.append(chunk_id)

    def remove_chunk(self, chunk_id: str) -> None:
        """Remove a chunk ID from this document.

        Args:
            chunk_id: ID of the chunk to remove
        """
        if chunk_id in self.chunk_ids:
            self.chunk_ids.remove(chunk_id)

    def get_chunk_count(self) -> int:
        """Get the number of chunks in this document.

        Returns:
            Number of chunks
        """
        return len(self.chunk_ids)

    def has_chunks(self) -> bool:
        """Check if this document has any chunks.

        Returns:
            True if document has chunks, False otherwise
        """
        return len(self.chunk_ids) > 0

    def validate_content(self) -> bool:
        """Validate that the document has content.

        Returns:
            True if valid, False otherwise
        """
        return bool(self.content and self.content.strip())
