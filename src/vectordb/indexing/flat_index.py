"""Flat (brute-force) vector index implementation.

This module provides a simple brute-force k-NN search implementation using
cosine similarity. While not optimized for large-scale datasets, it serves
as a baseline and works well for small to medium collections.
"""

from typing import Any, Self

import numpy as np

from ..domain.types import ChunkId
from .base import VectorIndex


class FlatIndex(VectorIndex):
    """Flat index with brute-force k-NN search using cosine similarity.

    This implementation stores all vectors in memory and performs exhaustive
    search by computing similarity with every vector. It's simple, reliable,
    and works well for datasets up to ~10K vectors.

    Attributes:
        _dimension: Vector dimensionality
        _vectors: Numpy array of shape (n_vectors, dimension)
        _chunk_ids: List mapping vector indices to chunk IDs
        _id_to_idx: Dictionary mapping chunk IDs to vector indices
    """

    def __init__(self, dimension: int) -> None:
        """Initialize a flat index.

        Args:
            dimension: Vector dimensionality (must be > 0)

        Raises:
            ValueError: If dimension <= 0
        """
        if dimension <= 0:
            raise ValueError(f"Dimension must be positive, got {dimension}")

        self._dimension = dimension
        # Start with empty arrays, will grow as needed
        self._vectors: np.ndarray = np.empty((0, dimension), dtype=np.float32)
        self._chunk_ids: list[ChunkId] = []
        self._id_to_idx: dict[ChunkId, int] = {}

    def insert(self, chunk_id: ChunkId, vector: list[float]) -> None:
        """Insert a vector into the index.

        Args:
            chunk_id: Unique identifier for the chunk
            vector: Embedding vector to insert

        Raises:
            ValueError: If vector dimension doesn't match or chunk_id already exists
        """
        if len(vector) != self._dimension:
            raise ValueError(
                f"Vector dimension {len(vector)} doesn't match index dimension {self._dimension}"
            )

        if chunk_id in self._id_to_idx:
            raise ValueError(f"Chunk ID {chunk_id} already exists in index")

        # Convert to numpy array and normalize
        vec_array = np.array(vector, dtype=np.float32)
        norm = np.linalg.norm(vec_array)
        if norm > 0:
            vec_array = vec_array / norm

        # Add to index
        idx = len(self._chunk_ids)
        self._vectors = np.vstack([self._vectors, vec_array])
        self._chunk_ids.append(chunk_id)
        self._id_to_idx[chunk_id] = idx

    def search(self, query: list[float], k: int, **kwargs: Any) -> list[tuple[ChunkId, float]]:
        """Search for k nearest neighbors using cosine similarity.

        Args:
            query: Query vector
            k: Number of nearest neighbors to return
            **kwargs: Ignored (for compatibility with other index types)

        Returns:
            List of (chunk_id, similarity_score) tuples, sorted by similarity
            in descending order (highest similarity first)

        Raises:
            ValueError: If query dimension doesn't match index dimension
        """
        if len(query) != self._dimension:
            raise ValueError(
                f"Query dimension {len(query)} doesn't match index dimension {self._dimension}"
            )

        if self.size() == 0:
            return []

        # Normalize query vector
        query_array = np.array(query, dtype=np.float32)
        query_norm = np.linalg.norm(query_array)
        if query_norm > 0:
            query_array = query_array / query_norm

        # Compute cosine similarities (dot product since vectors are normalized)
        similarities = np.dot(self._vectors, query_array)

        # Get top k indices
        k_clamped = min(k, len(similarities))
        top_k_indices = np.argsort(similarities)[-k_clamped:][::-1]

        # Return results with chunk IDs and scores
        return [(self._chunk_ids[idx], float(similarities[idx])) for idx in top_k_indices]

    def delete(self, chunk_id: ChunkId) -> bool:
        """Remove a vector from the index.

        Args:
            chunk_id: Unique identifier of the chunk to remove

        Returns:
            True if the chunk was found and deleted, False otherwise
        """
        if chunk_id not in self._id_to_idx:
            return False

        # Get the index to delete
        idx_to_delete = self._id_to_idx[chunk_id]

        # Remove from vectors array
        self._vectors = np.delete(self._vectors, idx_to_delete, axis=0)

        # Remove from chunk_ids list
        del self._chunk_ids[idx_to_delete]

        # Rebuild id_to_idx mapping (indices shift after deletion)
        self._id_to_idx = {cid: i for i, cid in enumerate(self._chunk_ids)}

        return True

    def get_state(self) -> dict[str, Any]:
        """Serialize the index state for persistence.

        Returns:
            Dictionary with index state that can be serialized to SQLite
        """
        return {
            "dimension": self._dimension,
            "vectors": self._vectors.tolist(),  # Convert numpy array to list
            "chunk_ids": [str(cid) for cid in self._chunk_ids],  # NewType to str
        }

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> Self:
        """Reconstruct the index from serialized state.

        Args:
            state: Dictionary containing serialized index state

        Returns:
            New FlatIndex instance restored from the state

        Raises:
            ValueError: If state is invalid or incompatible
        """
        try:
            dimension = state["dimension"]
            vectors_list = state["vectors"]
            chunk_ids_str = state["chunk_ids"]

            # Create index and restore state
            index = cls(dimension)
            if vectors_list:
                index._vectors = np.array(vectors_list, dtype=np.float32)
                index._chunk_ids = [ChunkId(cid) for cid in chunk_ids_str]
                index._id_to_idx = {cid: i for i, cid in enumerate(index._chunk_ids)}

            return index

        except KeyError as e:
            raise ValueError(f"Missing required state key: {e}") from e
        except (TypeError, ValueError) as e:
            raise ValueError(f"Invalid state format: {e}") from e

    def size(self) -> int:
        """Get the number of vectors in the index.

        Returns:
            Number of vectors currently in the index
        """
        return len(self._chunk_ids)

    def dimension(self) -> int:
        """Get the vector dimension for this index.

        Returns:
            Dimensionality of vectors in this index
        """
        return self._dimension


__all__ = ["FlatIndex"]
