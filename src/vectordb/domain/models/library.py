"""Library domain model."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict
from uuid import uuid7  # type: ignore[attr-defined]  # uuid7 added in Python 3.13+


@dataclass
class Library:
    """Domain model for a vector library.

    A library is a collection of documents and chunks with a specific
    vector dimension and indexing strategy.
    """

    library_id: str
    name: str
    description: str
    vector_dimension: int
    index_type: str  # flat|ivf|hnsw
    index_config: Dict[str, Any]
    metadata: Dict[str, Any]
    document_count: int = 0
    chunk_count: int = 0
    created_at: datetime = field(default_factory=datetime.utcnow)

    @classmethod
    def create(
        cls,
        name: str,
        description: str,
        vector_dimension: int,
        index_type: str = "flat",
        index_config: Dict[str, Any] | None = None,
        metadata: Dict[str, Any] | None = None,
    ) -> "Library":
        """Create a new library with generated UUID.

        Args:
            name: Library name
            description: Library description
            vector_dimension: Dimensionality of vectors (e.g., 384, 768, 1536)
            index_type: Type of index (flat, ivf, hnsw)
            index_config: Index-specific configuration parameters
            metadata: Additional metadata

        Returns:
            New Library instance
        """
        return cls(
            library_id=str(uuid7()),
            name=name,
            description=description,
            vector_dimension=vector_dimension,
            index_type=index_type,
            index_config=index_config or {},
            metadata=metadata or {},
            document_count=0,
            chunk_count=0,
            created_at=datetime.utcnow(),
        )

    def validate_index_type(self) -> bool:
        """Validate that index_type is one of the supported types.

        Returns:
            True if valid, False otherwise
        """
        return self.index_type in ("flat", "ivf", "hnsw")

    def validate_vector_dimension(self) -> bool:
        """Validate that vector_dimension is positive.

        Returns:
            True if valid, False otherwise
        """
        return self.vector_dimension > 0

    def increment_document_count(self) -> None:
        """Increment the document count."""
        self.document_count += 1

    def decrement_document_count(self) -> None:
        """Decrement the document count."""
        self.document_count = max(0, self.document_count - 1)

    def increment_chunk_count(self, count: int = 1) -> None:
        """Increment the chunk count.

        Args:
            count: Number to increment by (default: 1)
        """
        self.chunk_count += count

    def decrement_chunk_count(self, count: int = 1) -> None:
        """Decrement the chunk count.

        Args:
            count: Number to decrement by (default: 1)
        """
        self.chunk_count = max(0, self.chunk_count - count)
