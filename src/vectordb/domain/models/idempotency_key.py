"""Idempotency key domain model."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class IdempotencyKey:
    """Represents an idempotency key for preventing duplicate operations.

    Idempotency keys ensure that retried operations (e.g., after timeout or network failure)
    don't create duplicate resources. The key is client-generated and associated with
    a specific operation (create_document, create_chunk, etc.).

    Attributes:
        idempotency_key: Unique key (usually UUID with prefix, e.g., "ing_abc123...")
        operation_type: Type of operation ("create_document", "create_chunk", "create_library")
        resource_id: ID of the created resource (document_id, chunk_id, or library_id)
        created_at: When this key was first stored
        expires_at: When this key expires (TTL, usually 24 hours)
    """

    idempotency_key: str
    operation_type: str  # "create_document" | "create_chunk" | "create_library"
    resource_id: str
    created_at: datetime
    expires_at: datetime

    def is_expired(self, now: datetime | None = None) -> bool:
        """Check if this idempotency key has expired.

        Args:
            now: Current time (defaults to datetime.now if not provided)

        Returns:
            True if expired, False otherwise
        """
        if now is None:
            from datetime import UTC

            now = datetime.now(UTC)
        return now >= self.expires_at
