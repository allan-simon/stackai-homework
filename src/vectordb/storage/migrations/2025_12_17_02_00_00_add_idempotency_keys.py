"""Add idempotency_keys table for preventing duplicate operations on retry.

Timestamp: 2025-12-17-02-00-00

Adds idempotency_keys table to track operation idempotency keys with TTL support.
This enables clients to safely retry failed requests without creating duplicate resources.

The table stores:
- idempotency_key: Unique key provided by client (or auto-generated)
- operation_type: Type of operation (create_document, create_chunk, create_library)
- resource_id: ID of the created resource
- created_at: When the key was stored
- expires_at: When the key expires (default TTL: 24 hours)

This is part of the ingestion fault tolerance improvement series.
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate_2025_12_17_02_00_00_add_idempotency_keys(conn: aiosqlite.Connection) -> None:
    """Add idempotency_keys table for preventing duplicate operations on retry.

    Creates a new table to store idempotency keys with the following structure:
    - Primary key on idempotency_key
    - Indexes on expires_at (for cleanup) and (operation_type, resource_id) (for lookups)
    - CHECK constraint on operation_type to ensure valid values
    """
    logger.info("Applying migration: 2025-12-17-02-00-00 (add idempotency_keys table)")

    # Create idempotency_keys table
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS idempotency_keys (
            idempotency_key TEXT PRIMARY KEY,
            operation_type TEXT NOT NULL CHECK(operation_type IN ('create_document', 'create_chunk', 'create_library')),
            resource_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
        """
    )

    # Create index on expires_at for efficient cleanup queries
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_idempotency_expires
        ON idempotency_keys(expires_at)
        """
    )

    # Create composite index on (operation_type, resource_id) for efficient lookups
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_idempotency_resource
        ON idempotency_keys(operation_type, resource_id)
        """
    )

    await conn.commit()

    logger.info("Migration 2025-12-17-02-00-00 completed successfully")
