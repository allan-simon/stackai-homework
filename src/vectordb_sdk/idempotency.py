"""Idempotency key generation for VectorDB SDK."""

import uuid


def generate_idempotency_key(prefix: str = "ing") -> str:
    """Generate a unique idempotency key.

    Uses UUID v4 for randomness with a prefix to identify the purpose.

    Args:
        prefix: Prefix for the key (default: "ing" for ingestion)

    Returns:
        Idempotency key string (e.g., "ing_550e8400-e29b-41d4-a716-446655440000")

    Examples:
        >>> key = generate_idempotency_key()
        >>> assert key.startswith("ing_")
        >>> assert len(key) == 40  # "ing_" (4) + UUID (36)

        >>> key = generate_idempotency_key("test")
        >>> assert key.startswith("test_")
    """
    return f"{prefix}_{uuid.uuid4()}"
