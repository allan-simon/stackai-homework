"""Domain layer for Vector Database.

This package contains domain models, schemas, and exceptions.
"""

from .exceptions import (
    ConcurrencyError,
    DatabaseError,
    IndexNotBuiltError,
    InvalidIndexTypeError,
    ResourceAlreadyExistsError,
    ResourceNotFoundError,
    ValidationError,
    VectorDBException,
    VectorDimensionMismatchError,
)

__all__ = [
    "VectorDBException",
    "ResourceNotFoundError",
    "ResourceAlreadyExistsError",
    "ValidationError",
    "VectorDimensionMismatchError",
    "IndexNotBuiltError",
    "InvalidIndexTypeError",
    "DatabaseError",
    "ConcurrencyError",
]
