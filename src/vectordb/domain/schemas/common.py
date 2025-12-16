"""Common/shared Pydantic schemas for API responses."""

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

# Generic type variable for paginated data
T = TypeVar("T")


class PaginationMetadata(BaseModel):
    """Metadata about pagination state."""

    page: int = Field(..., ge=1, description="Current page number (1-indexed)")
    page_size: int = Field(..., ge=1, description="Number of items per page")
    total_items: int = Field(..., ge=0, description="Total number of items across all pages")
    total_pages: int = Field(..., ge=0, description="Total number of pages")
    has_next: bool = Field(..., description="Whether there is a next page")
    has_previous: bool = Field(..., description="Whether there is a previous page")

    model_config = {
        "json_schema_extra": {
            "example": {
                "page": 1,
                "page_size": 100,
                "total_items": 250,
                "total_pages": 3,
                "has_next": True,
                "has_previous": False,
            }
        }
    }


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated response wrapper.

    Wraps any list of items with pagination metadata.

    Example usage:
        PaginatedResponse[LibraryResponse](
            data=[library1, library2, ...],
            pagination=PaginationMetadata(...)
        )
    """

    data: list[T] = Field(..., description="List of items for the current page")
    pagination: PaginationMetadata = Field(..., description="Pagination metadata")

    model_config = {"from_attributes": True}
