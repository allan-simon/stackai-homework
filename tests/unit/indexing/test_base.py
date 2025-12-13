"""Tests for the base VectorIndex interface."""

import pytest
from typing import Any

from src.vectordb.domain.types import ChunkId
from src.vectordb.indexing.base import VectorIndex


def test_cannot_instantiate_abstract_class():
    """Test that VectorIndex cannot be instantiated directly."""
    with pytest.raises(TypeError, match="Can't instantiate abstract class"):
        VectorIndex()


def test_must_implement_all_methods():
    """Test that concrete implementations must implement all abstract methods."""

    # Missing implementations should raise TypeError
    class IncompleteIndex(VectorIndex):
        """Incomplete implementation missing required methods."""

        pass

    with pytest.raises(TypeError, match="Can't instantiate abstract class"):
        IncompleteIndex()


def test_complete_implementation_works():
    """Test that a complete implementation can be instantiated."""

    class ConcreteIndex(VectorIndex):
        """Complete implementation of VectorIndex for testing."""

        def __init__(self, dimension: int):
            self._dimension = dimension
            self._vectors: dict[ChunkId, list[float]] = {}

        def insert(self, chunk_id: ChunkId, vector: list[float]) -> None:
            """Insert a vector."""
            if len(vector) != self._dimension:
                raise ValueError(f"Expected dimension {self._dimension}")
            self._vectors[chunk_id] = vector

        def search(self, query: list[float], k: int, **kwargs: Any) -> list[tuple[ChunkId, float]]:
            """Search for k nearest neighbors."""
            return []

        def delete(self, chunk_id: ChunkId) -> bool:
            """Delete a vector."""
            if chunk_id in self._vectors:
                del self._vectors[chunk_id]
                return True
            return False

        def get_state(self) -> dict[str, Any]:
            """Get index state."""
            return {
                "dimension": self._dimension,
                "vectors": {str(k): v for k, v in self._vectors.items()},
            }

        @classmethod
        def from_state(cls, state: dict[str, Any]) -> "ConcreteIndex":
            """Restore from state."""
            index = cls(dimension=state["dimension"])
            index._vectors = {ChunkId(k): v for k, v in state["vectors"].items()}
            return index

        def size(self) -> int:
            """Get number of vectors."""
            return len(self._vectors)

        def dimension(self) -> int:
            """Get vector dimension."""
            return self._dimension

    # Should successfully instantiate
    index = ConcreteIndex(dimension=384)
    assert index.dimension() == 384
    assert index.size() == 0


def test_concrete_implementation_basic_operations():
    """Test basic operations of a concrete implementation."""

    class TestIndex(VectorIndex):
        """Simple test implementation."""

        def __init__(self, dimension: int):
            self._dimension = dimension
            self._vectors: dict[ChunkId, list[float]] = {}

        def insert(self, chunk_id: ChunkId, vector: list[float]) -> None:
            if len(vector) != self._dimension:
                raise ValueError(f"Expected dimension {self._dimension}")
            self._vectors[chunk_id] = vector

        def search(self, query: list[float], k: int, **kwargs: Any) -> list[tuple[ChunkId, float]]:
            return []

        def delete(self, chunk_id: ChunkId) -> bool:
            if chunk_id in self._vectors:
                del self._vectors[chunk_id]
                return True
            return False

        def get_state(self) -> dict[str, Any]:
            return {
                "dimension": self._dimension,
                "vectors": {str(k): v for k, v in self._vectors.items()},
            }

        @classmethod
        def from_state(cls, state: dict[str, Any]) -> "TestIndex":
            index = cls(dimension=state["dimension"])
            index._vectors = {ChunkId(k): v for k, v in state["vectors"].items()}
            return index

        def size(self) -> int:
            return len(self._vectors)

        def dimension(self) -> int:
            return self._dimension

    # Test operations
    index = TestIndex(dimension=3)

    # Insert
    chunk_id = ChunkId("chunk-1")
    vector = [1.0, 2.0, 3.0]
    index.insert(chunk_id, vector)
    assert index.size() == 1

    # Insert with wrong dimension should raise
    with pytest.raises(ValueError, match="Expected dimension"):
        index.insert(ChunkId("chunk-2"), [1.0, 2.0])

    # Delete existing
    assert index.delete(chunk_id) is True
    assert index.size() == 0

    # Delete non-existing
    assert index.delete(ChunkId("nonexistent")) is False


def test_serialization_round_trip():
    """Test that state serialization and deserialization work correctly."""

    class SerializableIndex(VectorIndex):
        """Index implementation with serialization support."""

        def __init__(self, dimension: int):
            self._dimension = dimension
            self._vectors: dict[ChunkId, list[float]] = {}

        def insert(self, chunk_id: ChunkId, vector: list[float]) -> None:
            if len(vector) != self._dimension:
                raise ValueError(f"Expected dimension {self._dimension}")
            self._vectors[chunk_id] = vector

        def search(self, query: list[float], k: int, **kwargs: Any) -> list[tuple[ChunkId, float]]:
            return []

        def delete(self, chunk_id: ChunkId) -> bool:
            if chunk_id in self._vectors:
                del self._vectors[chunk_id]
                return True
            return False

        def get_state(self) -> dict[str, Any]:
            return {
                "dimension": self._dimension,
                "vectors": {str(k): v for k, v in self._vectors.items()},
            }

        @classmethod
        def from_state(cls, state: dict[str, Any]) -> "SerializableIndex":
            index = cls(dimension=state["dimension"])
            index._vectors = {ChunkId(k): v for k, v in state["vectors"].items()}
            return index

        def size(self) -> int:
            return len(self._vectors)

        def dimension(self) -> int:
            return self._dimension

    # Create index and add data
    index1 = SerializableIndex(dimension=2)
    index1.insert(ChunkId("chunk-1"), [1.0, 2.0])
    index1.insert(ChunkId("chunk-2"), [3.0, 4.0])

    # Serialize
    state = index1.get_state()
    assert state["dimension"] == 2
    assert len(state["vectors"]) == 2

    # Deserialize
    index2 = SerializableIndex.from_state(state)
    assert index2.dimension() == 2
    assert index2.size() == 2

    # Verify data integrity
    assert index2._vectors[ChunkId("chunk-1")] == [1.0, 2.0]
    assert index2._vectors[ChunkId("chunk-2")] == [3.0, 4.0]
