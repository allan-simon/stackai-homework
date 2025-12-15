"""Custom exceptions for VectorDB SDK."""


class VectorDBError(Exception):
    """Base exception for all VectorDB SDK errors."""

    def __init__(self, message: str, status_code: int | None = None):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class VectorDBConnectionError(VectorDBError):
    """Raised when unable to connect to the VectorDB server."""

    def __init__(self, message: str = "Failed to connect to VectorDB server"):
        super().__init__(message, status_code=None)


class VectorDBNotFoundError(VectorDBError):
    """Raised when a requested resource is not found (404)."""

    def __init__(self, message: str = "Resource not found"):
        super().__init__(message, status_code=404)


class VectorDBValidationError(VectorDBError):
    """Raised when request validation fails (422)."""

    def __init__(self, message: str = "Validation error"):
        super().__init__(message, status_code=422)


class VectorDBConflictError(VectorDBError):
    """Raised when a resource conflict occurs (409)."""

    def __init__(self, message: str = "Resource conflict"):
        super().__init__(message, status_code=409)


class VectorDBServerError(VectorDBError):
    """Raised when the server returns a 5xx error."""

    def __init__(self, message: str = "Internal server error", status_code: int = 500):
        super().__init__(message, status_code=status_code)


class VectorDBNotLeaderError(VectorDBError):
    """Raised when a write operation is attempted on a non-leader node in a Raft cluster.

    This exception signals that the SDK should rediscover the leader and retry.
    """

    def __init__(self, message: str = "Not the leader", leader_id: str | None = None):
        super().__init__(message, status_code=500)
        self.leader_id = leader_id
