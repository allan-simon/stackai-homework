"""Base interface for vector indexes.

This module defines the abstract interface that all vector index implementations
must follow. It provides the contract for insert, search, delete, and state
management operations.
"""

from abc import ABC, abstractmethod
from typing import Any

from ..domain.types import ChunkId


class VectorIndex(ABC):
    """Abstract base class for vector indexes.

    This interface defines the contract for all vector index implementations
    (Flat, IVF, HNSW). Each implementation must provide methods for inserting,
    searching, and deleting vectors, as well as serialization support.
    """

    @abstractmethod
    def insert(self, chunk_id: ChunkId, vector: list[float]) -> None:
        """Insert a vector into the index.

        Args:
            chunk_id: Unique identifier for the chunk
            vector: Embedding vector to insert

        Raises:
            ValueError: If vector dimension doesn't match index dimension
        """
        pass

    @abstractmethod
    def search(self, query: list[float], k: int, **kwargs: Any) -> list[tuple[ChunkId, float]]:
        """Search for k nearest neighbors.

        Args:
            query: Query vector
            k: Number of nearest neighbors to return
            **kwargs: Index-specific search parameters (e.g., nprobe for IVF,
                     ef_search for HNSW)

        Returns:
            List of (chunk_id, similarity_score) tuples, sorted by similarity
            in descending order (highest similarity first)

        Raises:
            ValueError: If query dimension doesn't match index dimension
        """
        pass

    @abstractmethod
    def delete(self, chunk_id: ChunkId) -> bool:
        """Remove a vector from the index.

        Args:
            chunk_id: Unique identifier of the chunk to remove

        Returns:
            True if the chunk was found and deleted, False otherwise
        """
        pass

    @abstractmethod
    def get_state(self) -> dict[str, Any]:
        """Serialize the index state for persistence.

        Returns a dictionary containing all data needed to reconstruct the
        index, including vectors, metadata, and index-specific structures
        (e.g., IVF centroids, HNSW graph).

        Returns:
            Dictionary with index state that can be serialized to SQLite
        """
        pass

    @classmethod
    @abstractmethod
    def from_state(cls, state: dict[str, Any]) -> "VectorIndex":
        """Reconstruct the index from serialized state.

        Args:
            state: Dictionary containing serialized index state

        Returns:
            New VectorIndex instance restored from the state

        Raises:
            ValueError: If state is invalid or incompatible
        """
        pass

    @abstractmethod
    def size(self) -> int:
        """Get the number of vectors in the index.

        Returns:
            Number of vectors currently in the index
        """
        pass

    @abstractmethod
    def dimension(self) -> int:
        """Get the vector dimension for this index.

        Returns:
            Dimensionality of vectors in this index
        """
        pass


__all__ = ["VectorIndex"]
