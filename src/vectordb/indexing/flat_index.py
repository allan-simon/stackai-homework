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

    Uses a list-based storage during insertion to avoid quadratic memory usage
    from repeated array allocations. Vectors are compiled into a numpy array
    only when needed for search operations, with caching for efficiency.

    Attributes:
        _dimension: Vector dimensionality
        _vectors_list: List of normalized vectors (converted to array on demand)
        _vectors_cache: Cached numpy array for search operations
        _cache_valid: Whether the cached array is up to date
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
        # Use list for dynamic growth, convert to array only when needed for search
        self._vectors_list: list[np.ndarray] = []
        self._chunk_ids: list[ChunkId] = []
        self._id_to_idx: dict[ChunkId, int] = {}
        # Cache for the compiled numpy array
        self._vectors_cache: np.ndarray | None = None
        self._cache_valid = False

    def insert(self, chunk_id: ChunkId, vector: list[float] | np.ndarray) -> None:
        """Insert a vector into the index.

        Args:
            chunk_id: Unique identifier for the chunk
            vector: Embedding vector to insert (list or numpy array)

        Raises:
            ValueError: If vector dimension doesn't match or chunk_id already exists
        """
        if len(vector) != self._dimension:
            raise ValueError(
                f"Vector dimension {len(vector)} doesn't match index dimension {self._dimension}"
            )

        if chunk_id in self._id_to_idx:
            raise ValueError(f"Chunk ID {chunk_id} already exists in index")

        # Convert to numpy array if needed (avoid copy if already numpy array)
        vec_array = vector if isinstance(vector, np.ndarray) else np.array(vector, dtype=np.float32)
        if vec_array.dtype != np.float32:
            vec_array = vec_array.astype(np.float32)
        norm = np.linalg.norm(vec_array)
        if norm > 0:
            vec_array = vec_array / norm

        # Add to index (just append to list, no memory-intensive vstack)
        idx = len(self._chunk_ids)
        self._vectors_list.append(vec_array)
        self._chunk_ids.append(chunk_id)
        self._id_to_idx[chunk_id] = idx
        # Invalidate cache since we added a new vector
        self._cache_valid = False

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

        # Build numpy array from list if cache is invalid
        if not self._cache_valid or self._vectors_cache is None:
            self._vectors_cache = np.vstack(self._vectors_list)
            self._cache_valid = True

        # Normalize query vector
        query_array = np.array(query, dtype=np.float32)
        query_norm = np.linalg.norm(query_array)
        if query_norm > 0:
            query_array = query_array / query_norm

        # Compute cosine similarities (dot product since vectors are normalized)
        similarities = np.dot(self._vectors_cache, query_array)

        # Get top k indices using argpartition (12x faster than full sort!)
        # argpartition is O(n) vs argsort's O(n log n)
        k_clamped = min(k, len(similarities))
        if k_clamped == len(similarities):
            # If we want all results, just sort normally
            top_k_indices = np.argsort(similarities)[::-1]
        else:
            # Partition to get top k, then sort just those k elements
            top_k_unsorted = np.argpartition(similarities, -k_clamped)[-k_clamped:]
            top_k_indices = top_k_unsorted[np.argsort(similarities[top_k_unsorted])[::-1]]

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

        # Remove from vectors list
        del self._vectors_list[idx_to_delete]

        # Remove from chunk_ids list
        del self._chunk_ids[idx_to_delete]

        # Rebuild id_to_idx mapping (indices shift after deletion)
        self._id_to_idx = {cid: i for i, cid in enumerate(self._chunk_ids)}

        # Invalidate cache since we removed a vector
        self._cache_valid = False

        return True

    def get_state(self) -> dict[str, Any]:
        """Serialize the index state for persistence.

        Returns:
            Dictionary with index state that can be serialized to SQLite
        """
        return {
            "dimension": self._dimension,
            "vectors": [
                vec.tolist() for vec in self._vectors_list
            ],  # Convert each numpy array to list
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
                # Convert each vector list back to numpy array
                index._vectors_list = [np.array(vec, dtype=np.float32) for vec in vectors_list]
                index._chunk_ids = [ChunkId(cid) for cid in chunk_ids_str]
                index._id_to_idx = {cid: i for i, cid in enumerate(index._chunk_ids)}
                # Cache is invalid until first search
                index._cache_valid = False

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
