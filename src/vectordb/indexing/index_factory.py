"""Index factory for creating vector index instances.

This module provides a factory function to instantiate the appropriate vector
index implementation based on configuration. It handles parameter validation
and provides sensible defaults for each index type.
"""

import logging
from typing import Any

from .base import VectorIndex
from .flat_index import FlatIndex
from .hnsw_index import HNSWIndex
from .ivf_index import IVFIndex

logger = logging.getLogger(__name__)


def create_index(
    index_type: str,
    dimension: int,
    config: dict[str, Any] | None = None,
) -> VectorIndex:
    """Create a vector index instance based on type and configuration.

    Factory function that instantiates the appropriate VectorIndex implementation
    based on the specified index type. Applies default parameters for each index
    type if not provided in the config.

    Args:
        index_type: Type of index to create ("flat", "ivf", "hnsw")
        dimension: Vector dimensionality (must be > 0)
        config: Optional configuration parameters specific to the index type.
               For IVF: n_clusters, max_iterations, tolerance
               For HNSW: M, ef_construction, ef_search

    Returns:
        VectorIndex instance ready for use

    Raises:
        ValueError: If index_type is not supported or dimension is invalid
        ValueError: If configuration parameters are invalid

    Examples:
        >>> # Create a flat index
        >>> index = create_index("flat", dimension=768)

        >>> # Create an IVF index with custom config
        >>> index = create_index("ivf", dimension=768, config={"n_clusters": 50})

        >>> # Create an HNSW index with custom config
        >>> index = create_index("hnsw", dimension=1536, config={"M": 32})
    """
    if dimension <= 0:
        raise ValueError(f"Dimension must be positive, got {dimension}")

    config = config or {}

    if index_type == "flat":
        logger.info(f"Creating FlatIndex with dimension={dimension}")
        return FlatIndex(dimension=dimension)

    elif index_type == "ivf":
        # IVF default parameters
        n_clusters = config.get("n_clusters", 100)
        max_iterations = config.get("max_iterations", 20)
        tolerance = config.get("tolerance", 1e-4)

        logger.info(
            f"Creating IVFIndex with dimension={dimension}, "
            f"n_clusters={n_clusters}, max_iterations={max_iterations}"
        )
        return IVFIndex(
            dimension=dimension,
            n_clusters=n_clusters,
            max_iterations=max_iterations,
            tolerance=tolerance,
        )

    elif index_type == "hnsw":
        # HNSW default parameters
        M = config.get("M", 16)
        ef_construction = config.get("ef_construction", 200)
        ef_search = config.get("ef_search", 50)

        logger.info(
            f"Creating HNSWIndex with dimension={dimension}, "
            f"M={M}, ef_construction={ef_construction}, ef_search={ef_search}"
        )
        return HNSWIndex(
            dimension=dimension,
            M=M,
            ef_construction=ef_construction,
            ef_search=ef_search,
        )

    else:
        raise ValueError(
            f"Unsupported index type: {index_type}. "
            f"Supported types: flat, ivf, hnsw"
        )


__all__ = ["create_index"]
