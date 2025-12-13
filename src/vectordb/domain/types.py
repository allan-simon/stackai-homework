"""Domain type definitions for type-safe IDs."""

from typing import NewType

# Type-safe ID types to prevent mixing up different entity IDs
LibraryId = NewType("LibraryId", str)
DocumentId = NewType("DocumentId", str)
ChunkId = NewType("ChunkId", str)

__all__ = ["LibraryId", "DocumentId", "ChunkId"]
