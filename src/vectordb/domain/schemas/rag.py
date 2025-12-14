"""Pydantic schemas for RAG (Retrieval-Augmented Generation) API."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RAGRequest(BaseModel):
    """Schema for RAG requests.

    Used to validate incoming POST requests for RAG queries.
    The request accepts natural language text and performs the full RAG pipeline:
    - Generate embedding from text
    - Search vector database
    - Generate answer using LLM
    """

    query_text: str = Field(
        ...,
        min_length=1,
        max_length=5000,
        description="Natural language query text",
    )
    k: int = Field(
        default=5,
        gt=0,
        le=20,
        description="Number of relevant chunks to retrieve (max 20 for RAG)",
    )
    filters: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional metadata filters for search",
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
            "example": {
                "query_text": "What are the key principles of quantum mechanics?",
                "k": 5,
                "filters": {
                    "category": "science",
                    "language": "en",
                },
            }
        }
    )


class RAGSource(BaseModel):
    """Schema for a single source chunk in RAG response."""

    chunk_id: str = Field(..., description="Unique chunk identifier")
    document_id: str = Field(..., description="Parent document identifier")
    content: str = Field(..., description="Chunk text content")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Chunk metadata")
    score: float = Field(..., ge=0.0, le=1.0, description="Similarity score (0-1)")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                "content": "Quantum mechanics is a fundamental theory in physics...",
                "metadata": {
                    "section_title": "Introduction to Quantum Mechanics",
                    "page_number": 1,
                },
                "score": 0.95,
            }
        }
    )


class RAGResponse(BaseModel):
    """Schema for RAG responses.

    Returns the generated answer along with source chunks and workflow information.
    """

    answer: str = Field(..., description="Generated answer from LLM")
    sources: list[RAGSource] = Field(
        ...,
        description="Source chunks used to generate the answer",
    )
    query_text: str = Field(..., description="Original query text")
    library_id: str = Field(..., description="Library searched")
    workflow_id: str = Field(..., description="Temporal workflow ID for tracking")
    workflow_run_id: str = Field(..., description="Temporal workflow run ID")
    total_sources: int = Field(..., ge=0, description="Total number of source chunks retrieved")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "answer": (
                    "Quantum mechanics is a fundamental theory in physics that describes "
                    "the behavior of matter and energy at atomic and subatomic scales. "
                    "It introduces concepts like wave-particle duality and superposition."
                ),
                "sources": [
                    {
                        "chunk_id": "019383e6-c9d4-7000-8000-111111111111",
                        "document_id": "019383e5-b8c3-7000-8000-abcdef123456",
                        "content": "Quantum mechanics is a fundamental theory...",
                        "metadata": {"section_title": "Introduction"},
                        "score": 0.95,
                    }
                ],
                "query_text": "What are the key principles of quantum mechanics?",
                "library_id": "019383e4-a7f2-7000-8000-123456789abc",
                "workflow_id": "rag-workflow-abc123",
                "workflow_run_id": "def456-ghi789",
                "total_sources": 5,
            }
        }
    )


__all__ = ["RAGRequest", "RAGResponse", "RAGSource"]
