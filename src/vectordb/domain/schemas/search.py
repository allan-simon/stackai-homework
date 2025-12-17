"""Pydantic schemas for Search API validation."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .chunk import ChunkWithScore


class SearchRequest(BaseModel):
    """Schema for vector search requests.

    Used to validate incoming POST requests for similarity search.

    Metadata Filtering:
        Supports both simple equality and advanced operator-based filters:

        Simple equality (backward compatible):
            {"author": "John", "language": "en"}

        Operator-based filters:
            - eq: Equal (explicit equality)
            - ne: Not equal
            - gt: Greater than
            - gte: Greater than or equal
            - lt: Less than
            - lte: Less than or equal
            - in: Value in list
            - contains: List contains value (for array fields)
            - substring: String contains substring (for string fields, case-insensitive)

        Examples:
            {"year": {"gte": 2023}}  # Year >= 2023
            {"rating": {"gt": 4.5}}  # Rating > 4.5
            {"status": {"ne": "archived"}}  # Status != "archived"
            {"category": {"in": ["tech", "science"]}}  # Category in list
            {"tags": {"contains": "python"}}  # Tags array contains "python"
            {"full_path": {"substring": ".py"}}  # Filename contains ".py"

        Nested fields with dot notation:
            {"author.name": "John", "author.verified": True}
    """

    query_vector: list[float] = Field(
        ..., min_length=1, description="Query vector for similarity search"
    )
    k: int = Field(default=10, gt=0, le=1000, description="Number of results to return (max 1000)")
    filters: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Optional metadata filters. Supports equality and operators: "
            "eq, ne, gt, gte, lt, lte, in, contains, substring. "
            "Use dot notation for nested fields (e.g., 'author.name')."
        ),
    )
    include_vectors: bool = Field(
        default=False, description="Whether to include vectors in response (default: False)"
    )

    @field_validator("query_vector")
    @classmethod
    def validate_query_vector_values(cls, v: list[float]) -> list[float]:
        """Validate that all vector elements are numeric."""
        if not all(isinstance(x, (int, float)) for x in v):
            raise ValueError("Query vector must contain only numeric values")
        return v

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "description": "Simple equality filters (backward compatible)",
                    "value": {
                        "query_vector": [0.1, 0.2, 0.3],
                        "k": 10,
                        "filters": {
                            "author": "John Doe",
                            "language": "en",
                        },
                        "include_vectors": False,
                    },
                },
                {
                    "description": "Advanced operator-based filters",
                    "value": {
                        "query_vector": [0.1, 0.2, 0.3],
                        "k": 10,
                        "filters": {
                            "year": {"gte": 2023},
                            "rating": {"gt": 4.5},
                            "views": {"lt": 10000},
                            "status": {"ne": "archived"},
                            "category": {"in": ["tech", "science", "engineering"]},
                            "tags": {"contains": "python"},
                        },
                        "include_vectors": False,
                    },
                },
                {
                    "description": "Mixed equality and operator filters with nested fields",
                    "value": {
                        "query_vector": [0.1, 0.2, 0.3],
                        "k": 10,
                        "filters": {
                            "language": "python",
                            "year": {"gte": 2023},
                            "author.verified": True,
                            "tags": {"contains": "tutorial"},
                        },
                        "include_vectors": True,
                    },
                },
            ]
        }
    )


class SearchResponse(BaseModel):
    """Schema for search responses.

    Returns a list of chunks with similarity scores, ordered by relevance.
    """

    results: list[ChunkWithScore] = Field(..., description="Search results with similarity scores")
    total: int = Field(..., ge=0, description="Total number of results returned")
    query_dimension: int = Field(..., gt=0, description="Dimensionality of the query vector")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "results": [
                    {
                        "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                        "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                        "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                        "content": "FastAPI is a modern, fast web framework",
                        "vector": [0.1, 0.2, 0.3],
                        "metadata": {
                            "chunk_index": 0,
                            "section_title": "Introduction",
                            "page_number": 1,
                        },
                        "created_at": "2024-12-13T10:35:30Z",
                        "score": 0.95,
                    }
                ],
                "total": 1,
                "query_dimension": 768,
            }
        }
    )


class TextSearchRequest(BaseModel):
    """Schema for text-based search requests.

    Used for natural language queries that are converted to embeddings
    before performing vector search.
    """

    query_text: str = Field(
        ..., min_length=1, max_length=5000, description="Natural language query text"
    )
    k: int = Field(default=10, gt=0, le=1000, description="Number of results to return (max 1000)")
    filters: dict[str, Any] = Field(default_factory=dict, description="Optional metadata filters")
    include_vectors: bool = Field(
        default=False, description="Whether to include vectors in response (default: False)"
    )

    @field_validator("query_text")
    @classmethod
    def validate_query_text_not_empty(cls, v: str) -> str:
        """Validate that query text is not empty or only whitespace."""
        if not v.strip():
            raise ValueError("Query text cannot be empty or only whitespace")
        return v

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "description": "Simple text search with filters",
                    "value": {
                        "query_text": "quantum mechanics principles",
                        "k": 10,
                        "filters": {
                            "category": "science",
                            "language": "en",
                        },
                        "include_vectors": False,
                    },
                },
                {
                    "description": "Text search with advanced operator filters",
                    "value": {
                        "query_text": "machine learning tutorial",
                        "k": 10,
                        "filters": {
                            "year": {"gte": 2023},
                            "rating": {"gt": 4.5},
                            "tags": {"contains": "beginner"},
                        },
                        "include_vectors": False,
                    },
                },
            ]
        }
    )
