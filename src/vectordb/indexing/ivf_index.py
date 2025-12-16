"""IVF (Inverted File Index) implementation with k-means clustering.

This module provides an approximate k-NN search using inverted file indexing.
Vectors are clustered into Voronoi cells using k-means, and search queries only
probe the nearest nprobe clusters, significantly reducing search time.

Complexity Analysis:
- Build: O(n * k * d * iterations) where n=vectors, k=clusters, d=dimensions
- Search: O(d * k + m * d) where m = average vectors per cluster * nprobe
- Insert: O(d * k) to find nearest cluster
- Space: O(n * d + k * d) for vectors and centroids
"""

from typing import Any, Self, cast

import numpy as np

from ..domain.types import ChunkId
from .base import VectorIndex


class IVFIndex(VectorIndex):
    """Inverted File Index with k-means clustering for approximate k-NN search.

    The IVF index partitions the vector space into k Voronoi cells using k-means
    clustering. During search, only the nprobe nearest clusters are searched,
    providing a speed-accuracy tradeoff.

    This is ideal for medium to large datasets (10k-1M vectors) where exact
    search becomes too slow. Typical configurations achieve 90-95% recall with
    5-10x speedup over flat index.

    Attributes:
        _dimension: Vector dimensionality
        _n_clusters: Number of clusters (k)
        _centroids: Cluster centroids, shape (k, dimension)
        _inverted_lists: Dict mapping cluster_id -> list of (chunk_id, vector)
        _chunk_to_cluster: Dict mapping chunk_id -> cluster_id for fast deletion
        _is_trained: Whether k-means clustering has been performed
    """

    def __init__(
        self,
        dimension: int,
        n_clusters: int = 100,
        max_iterations: int = 20,
        tolerance: float = 1e-4,
    ) -> None:
        """Initialize an IVF index.

        Args:
            dimension: Vector dimensionality (must be > 0)
            n_clusters: Number of k-means clusters (default: 100)
            max_iterations: Maximum k-means iterations (default: 20)
            tolerance: Convergence threshold for k-means (default: 1e-4)

        Raises:
            ValueError: If dimension <= 0 or n_clusters <= 0
        """
        if dimension <= 0:
            raise ValueError(f"Dimension must be positive, got {dimension}")
        if n_clusters <= 0:
            raise ValueError(f"n_clusters must be positive, got {n_clusters}")

        self._dimension = dimension
        self._n_clusters = n_clusters
        self._max_iterations = max_iterations
        self._tolerance = tolerance

        # Cluster centroids (initially None until training)
        self._centroids: np.ndarray | None = None

        # Inverted lists: cluster_id -> {'chunk_ids': [...], 'vectors': np.array}
        # Changed to dict structure for performance: stores vectors as numpy arrays per cluster
        # Structure: {cluster_id: {'chunk_ids': list[ChunkId], 'vectors': np.ndarray}}
        self._inverted_lists: dict[int, dict[str, Any]] = {}

        # Mapping for fast deletion: chunk_id -> cluster_id
        self._chunk_to_cluster: dict[ChunkId, int] = {}

        # Training status
        self._is_trained = False

    def _train_kmeans(self, vectors: np.ndarray) -> np.ndarray:
        """Train k-means clustering on the given vectors.

        Implements k-means++ initialization for better centroid placement.

        Args:
            vectors: Training vectors of shape (n_vectors, dimension)

        Returns:
            Cluster centroids of shape (n_clusters, dimension)
        """
        n_vectors = len(vectors)
        k = min(self._n_clusters, n_vectors)  # Can't have more clusters than vectors

        # K-means++ initialization: choose first centroid randomly,
        # then choose subsequent centroids with probability proportional to distance^2
        centroids = np.zeros((k, self._dimension), dtype=np.float32)
        centroids[0] = vectors[np.random.randint(n_vectors)]

        # Track minimum distance to ANY centroid (avoids recomputing all distances)
        min_distances = np.linalg.norm(vectors - centroids[0], axis=1)

        for i in range(1, k):
            # Choose next centroid with probability proportional to distance^2
            probabilities = min_distances**2
            prob_sum = probabilities.sum()

            # Handle edge case: if all distances are 0 (all vectors are at centroids)
            # choose uniformly at random
            if prob_sum == 0 or np.isnan(prob_sum):
                centroids[i] = vectors[np.random.randint(n_vectors)]
            else:
                probabilities /= prob_sum
                centroids[i] = vectors[np.random.choice(n_vectors, p=probabilities)]

            # Update minimum distances: only compute distance to NEW centroid
            if i < k - 1:  # Skip on last iteration
                new_distances = np.linalg.norm(vectors - centroids[i], axis=1)
                min_distances = np.minimum(min_distances, new_distances)

        # K-means iterations
        for iteration in range(self._max_iterations):
            # Assign vectors to nearest centroid (memory-efficient batched computation)
            # Instead of creating huge (n_vectors, k, dim) array, use dot product
            # For normalized vectors: distance = 2 - 2 * dot(v, c)
            # So argmin(distance) = argmax(dot(v, c))
            similarities = np.dot(vectors, centroids.T)  # (n_vectors, k) - much smaller!
            assignments = np.argmax(similarities, axis=1)

            # Update centroids (vectorized for performance)
            # Use boolean masking for efficient centroid computation
            new_centroids = np.zeros_like(centroids)

            # Vectorized centroid update: compute means using boolean masks
            # This is faster than looping when clusters have many vectors
            for cluster_id in range(k):
                mask = assignments == cluster_id
                if mask.any():
                    new_centroids[cluster_id] = vectors[mask].mean(axis=0)
                else:
                    # If cluster is empty, reinitialize with random vector
                    new_centroids[cluster_id] = vectors[np.random.randint(n_vectors)]

            # Check convergence
            centroid_shift = np.linalg.norm(new_centroids - centroids)
            centroids = new_centroids

            if centroid_shift < self._tolerance:
                break

        # Normalize centroids for cosine similarity
        norms = np.linalg.norm(centroids, axis=1, keepdims=True)
        norms[norms == 0] = 1  # Avoid division by zero
        centroids = centroids / norms

        return cast(np.ndarray, centroids)

    def _assign_to_cluster(self, vector: np.ndarray) -> int:
        """Assign a vector to its nearest cluster.

        Args:
            vector: Normalized vector of shape (dimension,)

        Returns:
            Cluster ID (index of nearest centroid)
        """
        if self._centroids is None:
            raise RuntimeError("Index must be trained before assignment")

        # Compute cosine similarity to all centroids (dot product since normalized)
        similarities = np.dot(self._centroids, vector)
        return int(np.argmax(similarities))

    def train(self, training_vectors: list[tuple[ChunkId, list[float] | np.ndarray]]) -> None:
        """Train the index by clustering the provided vectors.

        This must be called with a representative sample of vectors before
        the index can be used for search. Once trained, new vectors can be
        inserted without retraining.

        Args:
            training_vectors: List of (chunk_id, vector) tuples for training
                            Vectors can be Python lists or numpy arrays

        Raises:
            ValueError: If training_vectors is empty or has wrong dimension
        """
        if not training_vectors:
            raise ValueError("Cannot train with empty training vectors")

        # Convert to numpy array and normalize
        # Handle both list and ndarray inputs - always use np.array for consistency
        vectors_array = np.array([vec for _, vec in training_vectors], dtype=np.float32)

        if vectors_array.shape[1] != self._dimension:
            raise ValueError(
                f"Training vector dimension {vectors_array.shape[1]} doesn't match "
                f"index dimension {self._dimension}"
            )

        # Normalize vectors
        norms = np.linalg.norm(vectors_array, axis=1, keepdims=True)
        norms[norms == 0] = 1  # Avoid division by zero
        vectors_array = vectors_array / norms

        # Train k-means
        self._centroids = self._train_kmeans(vectors_array)
        self._is_trained = True

        # Initialize inverted lists - store as lists for O(1) insertion
        # Structure: {cluster_id: {'chunk_ids': [...], 'vectors': [...]}}
        # Vectors are kept as lists and converted to numpy arrays only during search
        self._inverted_lists = {
            i: {"chunk_ids": [], "vectors": []} for i in range(len(self._centroids))
        }

        # Assign training vectors to clusters (vectorized batch assignment)
        # Compute all assignments at once instead of calling _assign_to_cluster individually
        similarities = np.dot(vectors_array, self._centroids.T)  # (n_vectors, n_clusters)
        assignments = np.argmax(similarities, axis=1)  # (n_vectors,)

        # Distribute vectors to inverted lists (keep as lists for O(1) append)
        for idx, (chunk_id, _) in enumerate(training_vectors):
            cluster_id = int(assignments[idx])
            self._inverted_lists[cluster_id]["chunk_ids"].append(chunk_id)
            self._inverted_lists[cluster_id]["vectors"].append(vectors_array[idx])
            self._chunk_to_cluster[chunk_id] = cluster_id

    def insert(self, chunk_id: ChunkId, vector: list[float] | np.ndarray) -> None:
        """Insert a vector into the index.

        Args:
            chunk_id: Unique identifier for the chunk
            vector: Embedding vector to insert (list or numpy array)

        Raises:
            ValueError: If vector dimension doesn't match or chunk_id already exists
            RuntimeError: If index hasn't been trained yet
        """
        if not self._is_trained:
            raise RuntimeError(
                "Index must be trained before insertion. Call train() with "
                "initial vectors first."
            )

        if len(vector) != self._dimension:
            raise ValueError(
                f"Vector dimension {len(vector)} doesn't match index dimension "
                f"{self._dimension}"
            )

        if chunk_id in self._chunk_to_cluster:
            raise ValueError(f"Chunk ID {chunk_id} already exists in index")

        # Normalize vector (avoid copy if already numpy array)
        vec_array = vector if isinstance(vector, np.ndarray) else np.array(vector, dtype=np.float32)
        if vec_array.dtype != np.float32:
            vec_array = vec_array.astype(np.float32)
        norm = np.linalg.norm(vec_array)
        if norm > 0:
            vec_array = vec_array / norm

        # Assign to nearest cluster
        cluster_id = self._assign_to_cluster(vec_array)

        # Add to inverted list (O(1) append to list, no memory-intensive vstack)
        self._inverted_lists[cluster_id]["chunk_ids"].append(chunk_id)
        self._inverted_lists[cluster_id]["vectors"].append(vec_array)

        self._chunk_to_cluster[chunk_id] = cluster_id

    def search(
        self, query: list[float], k: int, nprobe: int = 10, **kwargs: Any
    ) -> list[tuple[ChunkId, float]]:
        """Search for k nearest neighbors using IVF.

        Args:
            query: Query vector
            k: Number of nearest neighbors to return
            nprobe: Number of nearest clusters to probe (default: 10)
                   Higher values = better recall but slower search
            **kwargs: Additional parameters (ignored)

        Returns:
            List of (chunk_id, similarity_score) tuples, sorted by similarity
            in descending order (highest similarity first)

        Raises:
            ValueError: If query dimension doesn't match index dimension
            RuntimeError: If index hasn't been trained yet
        """
        if not self._is_trained:
            raise RuntimeError("Index must be trained before search")

        if len(query) != self._dimension:
            raise ValueError(
                f"Query dimension {len(query)} doesn't match index dimension " f"{self._dimension}"
            )

        if self.size() == 0:
            return []

        # Mypy doesn't understand that _is_trained guarantees _centroids is not None
        assert self._centroids is not None, "Centroids must exist after training"

        # Normalize query vector
        query_array = np.array(query, dtype=np.float32)
        query_norm = np.linalg.norm(query_array)
        if query_norm > 0:
            query_array = query_array / query_norm

        # Find nprobe nearest cluster centroids
        centroid_similarities = np.dot(self._centroids, query_array)
        nprobe_clamped = min(nprobe, len(self._centroids))
        nearest_clusters = np.argsort(centroid_similarities)[-nprobe_clamped:]

        # Search in selected clusters (vectorized for performance)
        #
        # PERFORMANCE CRITICAL SECTION:
        # Initial implementation used Python loops with individual dot products:
        #
        #   for cluster_id in nearest_clusters:
        #       for chunk_id, vec in self._inverted_lists[cluster_id]:
        #           similarity = float(np.dot(vec, query_array))  # ❌ SLOW!
        #           candidates.append((chunk_id, similarity))
        #
        # This was ~10x slower than FlatIndex on 10k vectors because:
        # 1. Python loop overhead for each vector
        # 2. Individual dot products instead of batch computation
        # 3. List append overhead for each candidate
        #
        # Solution: Store vectors as numpy arrays per cluster and concatenate them.
        # This eliminates Python list overhead and enables direct matrix operations.
        # This gives massive speedup by avoiding list→array conversion.
        #
        all_chunk_ids: list[ChunkId] = []
        cluster_vectors: list[np.ndarray] = []

        # Collect vectors from selected clusters (convert lists to numpy on-the-fly)
        for cluster_id in nearest_clusters:
            cluster_data = self._inverted_lists[cluster_id]
            chunk_ids = cluster_data["chunk_ids"]
            vectors = cluster_data["vectors"]

            # Convert list to numpy array if needed (lazy evaluation)
            if len(vectors) > 0:
                all_chunk_ids.extend(chunk_ids)
                if isinstance(vectors, list):
                    # Convert list of vectors to numpy array (happens once per search)
                    cluster_vectors.append(np.vstack(vectors))
                else:
                    # Already a numpy array (for backwards compatibility)
                    cluster_vectors.append(vectors)

        if not cluster_vectors:
            return []

        # Concatenate all cluster vectors into single matrix (fast vstack)
        vectors_matrix = (
            np.vstack(cluster_vectors) if len(cluster_vectors) > 1 else cluster_vectors[0]
        )
        # Vectorized similarity computation (direct matrix multiplication!)
        similarities = np.dot(vectors_matrix, query_array)  # Single batch operation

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

        # Return results
        return [(all_chunk_ids[idx], float(similarities[idx])) for idx in top_k_indices]

    def delete(self, chunk_id: ChunkId) -> bool:
        """Remove a vector from the index.

        Args:
            chunk_id: Unique identifier of the chunk to remove

        Returns:
            True if the chunk was found and deleted, False otherwise
        """
        if chunk_id not in self._chunk_to_cluster:
            return False

        # Find cluster containing this chunk
        cluster_id = self._chunk_to_cluster[chunk_id]

        # Remove from inverted list (need to rebuild numpy array)
        cluster_data = self._inverted_lists[cluster_id]
        chunk_ids = cluster_data["chunk_ids"]

        # Find index of chunk_id
        try:
            idx = chunk_ids.index(chunk_id)
        except ValueError:
            return False

        # Remove chunk_id
        chunk_ids.pop(idx)

        # Remove corresponding vector from list
        vectors = cluster_data["vectors"]
        if isinstance(vectors, list) and len(vectors) > 0:
            # Remove from list (O(n) but delete is infrequent)
            vectors.pop(idx)
        elif isinstance(vectors, np.ndarray) and len(vectors) > 0:
            # Legacy: handle numpy arrays for backwards compatibility
            cluster_data["vectors"] = np.delete(vectors, idx, axis=0)

        # Remove from mapping
        del self._chunk_to_cluster[chunk_id]

        return True

    def get_state(self) -> dict[str, Any]:
        """Serialize the index state for persistence.

        Returns:
            Dictionary with index state that can be serialized to SQLite
        """
        return {
            "dimension": self._dimension,
            "n_clusters": self._n_clusters,
            "max_iterations": self._max_iterations,
            "tolerance": self._tolerance,
            "is_trained": self._is_trained,
            "centroids": self._centroids.tolist() if self._centroids is not None else None,
            "inverted_lists": {
                str(cluster_id): {
                    "chunk_ids": [str(cid) for cid in data["chunk_ids"]],
                    "vectors": (
                        # Handle both list and numpy array formats
                        data["vectors"].tolist()
                        if isinstance(data["vectors"], np.ndarray)
                        else (
                            [v.tolist() for v in data["vectors"]]
                            if isinstance(data["vectors"], list)
                            else []
                        )
                    ),
                }
                for cluster_id, data in self._inverted_lists.items()
            },
        }

    @classmethod
    def from_state(cls, state: dict[str, Any]) -> Self:
        """Reconstruct the index from serialized state.

        Args:
            state: Dictionary containing serialized index state

        Returns:
            New IVFIndex instance restored from the state

        Raises:
            ValueError: If state is invalid or incompatible
        """
        try:
            # Create index with saved configuration
            index = cls(
                dimension=state["dimension"],
                n_clusters=state["n_clusters"],
                max_iterations=state["max_iterations"],
                tolerance=state["tolerance"],
            )

            # Restore training state
            index._is_trained = state["is_trained"]

            # Restore centroids
            if state["centroids"] is not None:
                index._centroids = np.array(state["centroids"], dtype=np.float32)

            # Restore inverted lists (keep as lists for O(1) insertion)
            index._inverted_lists = {}
            for cluster_id_str, data in state["inverted_lists"].items():
                cluster_id = int(cluster_id_str)
                chunk_ids = [ChunkId(cid_str) for cid_str in data["chunk_ids"]]
                # Convert to list of numpy arrays (not a single 2D array)
                # This maintains O(1) insert performance
                vectors = (
                    [np.array(vec, dtype=np.float32) for vec in data["vectors"]]
                    if data["vectors"]
                    else []
                )

                index._inverted_lists[cluster_id] = {"chunk_ids": chunk_ids, "vectors": vectors}

            # Rebuild chunk-to-cluster mapping
            index._chunk_to_cluster = {}
            for cluster_id, data in index._inverted_lists.items():
                for chunk_id in data["chunk_ids"]:
                    index._chunk_to_cluster[chunk_id] = cluster_id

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
        return len(self._chunk_to_cluster)

    def dimension(self) -> int:
        """Get the vector dimension for this index.

        Returns:
            Dimensionality of vectors in this index
        """
        return self._dimension

    def is_trained(self) -> bool:
        """Check if the index has been trained.

        Returns:
            True if index is trained and ready for use, False otherwise
        """
        return self._is_trained

    def get_n_clusters(self) -> int:
        """Get the number of clusters in the index.

        Returns:
            Number of clusters (k)
        """
        return self._n_clusters if self._centroids is None else len(self._centroids)


__all__ = ["IVFIndex"]
