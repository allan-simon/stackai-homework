"""Pydantic schemas for API validation and serialization.

This module contains all Pydantic models used for:
- Request validation (Create, Update schemas)
- Response serialization (Response schemas)
- API documentation (via OpenAPI/Swagger)

These schemas are separate from domain models and serve as DTOs
(Data Transfer Objects) at the API boundary.
"""

from .chunk import ChunkCreate, ChunkResponse, ChunkUpdate, ChunkWithScore
from .common import PaginatedResponse, PaginationMetadata
from .document import DocumentCreate, DocumentResponse, DocumentUpdate
from .library import LibraryCreate, LibraryResponse, LibraryUpdate
from .search import SearchRequest, SearchResponse

__all__ = [
    # Common schemas
    "PaginatedResponse",
    "PaginationMetadata",
    # Library schemas
    "LibraryCreate",
    "LibraryUpdate",
    "LibraryResponse",
    # Document schemas
    "DocumentCreate",
    "DocumentUpdate",
    "DocumentResponse",
    # Chunk schemas
    "ChunkCreate",
    "ChunkUpdate",
    "ChunkResponse",
    "ChunkWithScore",
    # Search schemas
    "SearchRequest",
    "SearchResponse",
]
