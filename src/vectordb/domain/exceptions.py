"""Domain-specific exceptions for the Vector Database.

These exceptions represent business logic errors and validation failures
that occur in the domain layer.
"""


class VectorDBException(Exception):
    """Base exception for all Vector Database errors."""

    pass


class ResourceNotFoundError(VectorDBException):
    """Raised when a requested resource (library, document, chunk) is not found."""

    def __init__(self, resource_type: str, resource_id: str):
        self.resource_type = resource_type
        self.resource_id = resource_id
        super().__init__(f"{resource_type} with id '{resource_id}' not found")


class ResourceAlreadyExistsError(VectorDBException):
    """Raised when attempting to create a resource that already exists."""

    def __init__(self, resource_type: str, identifier: str):
        self.resource_type = resource_type
        self.identifier = identifier
        super().__init__(f"{resource_type} with identifier '{identifier}' already exists")


class ValidationError(VectorDBException):
    """Raised when input validation fails."""

    def __init__(self, message: str, field: str | None = None):
        self.field = field
        super().__init__(f"Validation error{f' on field {field}' if field else ''}: {message}")


class VectorDimensionMismatchError(VectorDBException):
    """Raised when vector dimensions don't match the library configuration."""

    def __init__(self, expected: int, actual: int):
        self.expected = expected
        self.actual = actual
        super().__init__(f"Vector dimension mismatch: expected {expected} dimensions, got {actual}")


class IndexNotBuiltError(VectorDBException):
    """Raised when attempting to search an index that hasn't been built yet."""

    def __init__(self, library_id: str):
        self.library_id = library_id
        super().__init__(f"Index for library '{library_id}' has not been built yet")


class InvalidIndexTypeError(VectorDBException):
    """Raised when an invalid index type is specified."""

    def __init__(self, index_type: str, valid_types: list[str]):
        self.index_type = index_type
        self.valid_types = valid_types
        super().__init__(
            f"Invalid index type '{index_type}'. Valid types: {', '.join(valid_types)}"
        )


class DatabaseError(VectorDBException):
    """Raised when a database operation fails."""

    def __init__(self, message: str, original_error: Exception | None = None):
        self.original_error = original_error
        super().__init__(f"Database error: {message}")


class ConcurrencyError(VectorDBException):
    """Raised when a concurrency-related error occurs (e.g., deadlock, timeout)."""

    def __init__(self, message: str):
        super().__init__(f"Concurrency error: {message}")


class NotLeaderError(VectorDBException):
    """Raised when a write operation is attempted on a non-leader node in a Raft cluster.

    The client should retry the operation on the current leader node.
    """

    def __init__(self, current_leader: str | None = None, message: str | None = None):
        self.current_leader = current_leader
        if message:
            super().__init__(message)
        elif current_leader:
            super().__init__(f"This node is not the leader. Current leader: {current_leader}")
        else:
            super().__init__("This node is not the leader. Leader unknown.")
