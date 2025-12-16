"""Database schema migrations.

Each migration is an async function that takes a connection and applies
changes to bring the schema from version N to N+1.

Migrations are named with timestamps (YYYY-MM-DD-HH-MM-SS) and applied in order.
"""

import logging
from collections.abc import Awaitable, Callable

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate_2025_01_15_10_00_00_initial_schema(conn: aiosqlite.Connection) -> None:
    """Create initial schema with count columns.

    Timestamp: 2025-01-15-10-00-00
    """
    logger.info("Applying migration: 2025-01-15-10-00-00 (initial schema)")

    await conn.executescript(
        """
-- Metadata table to track schema version
CREATE TABLE IF NOT EXISTS _schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Libraries table (v1 with count columns)
CREATE TABLE IF NOT EXISTS libraries (
    library_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    vector_dimension INTEGER NOT NULL,
    index_type TEXT NOT NULL CHECK(index_type IN ('flat', 'ivf', 'hnsw')),
    index_config TEXT NOT NULL,
    metadata TEXT NOT NULL,
    document_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- Documents table
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    library_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata TEXT NOT NULL,
    chunk_ids TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (library_id) REFERENCES libraries(library_id) ON DELETE CASCADE
);

-- Chunks table
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    content TEXT NOT NULL,
    vector BLOB NOT NULL,
    metadata TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (document_id) REFERENCES documents(document_id) ON DELETE CASCADE
);

-- Index snapshots table
CREATE TABLE IF NOT EXISTS index_snapshots (
    library_id TEXT PRIMARY KEY,
    index_type TEXT NOT NULL CHECK(index_type IN ('flat', 'ivf', 'hnsw')),
    index_state BLOB NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (library_id) REFERENCES libraries(library_id) ON DELETE CASCADE
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_documents_library_id ON documents(library_id);
CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks(document_id);
"""
    )

    logger.info("Migration 2025-01-15-10-00-00 completed successfully")


async def migrate_2025_01_20_14_00_00_remove_count_columns(conn: aiosqlite.Connection) -> None:
    """Remove count columns from libraries table.

    Timestamp: 2025-01-20-14-00-00

    Removes obsolete document_count and chunk_count columns from libraries.
    Counts are now calculated dynamically via SQL subqueries.
    """
    logger.info("Applying migration: 2025-01-20-14-00-00 (remove count columns)")

    await conn.execute(
        """
        CREATE TABLE libraries_new (
            library_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            vector_dimension INTEGER NOT NULL,
            index_type TEXT NOT NULL CHECK(index_type IN ('flat', 'ivf', 'hnsw')),
            index_config TEXT NOT NULL,
            metadata TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )

    await conn.execute(
        """
        INSERT INTO libraries_new (
            library_id, name, description, vector_dimension,
            index_type, index_config, metadata, created_at
        )
        SELECT
            library_id, name, description, vector_dimension,
            index_type, index_config, metadata, created_at
        FROM libraries
        """
    )

    await conn.execute("DROP TABLE libraries")
    await conn.execute("ALTER TABLE libraries_new RENAME TO libraries")
    await conn.commit()

    logger.info("Migration 2025-01-20-14-00-00 completed successfully")


# Migrations registry: timestamp -> migration function (ordered dict)
# Timestamps ensure unique IDs and avoid merge conflicts
# Migrations are applied in chronological order
MIGRATIONS: dict[str, Callable[[aiosqlite.Connection], Awaitable[None]]] = {
    "2025-01-15-10-00-00": migrate_2025_01_15_10_00_00_initial_schema,
    "2025-01-20-14-00-00": migrate_2025_01_20_14_00_00_remove_count_columns,
}


async def apply_migrations(conn: aiosqlite.Connection, from_timestamp: str | None) -> str:
    """Apply all migrations after the given timestamp.

    Args:
        conn: Database connection
        from_timestamp: Last applied migration timestamp (None for fresh database)

    Returns:
        The timestamp of the last applied migration

    Raises:
        ValueError: If migrations are not in chronological order
    """
    migration_timestamps = list(MIGRATIONS.keys())

    if not migration_timestamps:
        raise ValueError("No migrations defined")

    # Find migrations to apply
    if from_timestamp is None:
        # Fresh database - apply all migrations
        migrations_to_apply = migration_timestamps
        logger.info(f"Applying all {len(migrations_to_apply)} migrations to fresh database")
    else:
        # Find migrations after from_timestamp
        try:
            last_index = migration_timestamps.index(from_timestamp)
            migrations_to_apply = migration_timestamps[last_index + 1 :]
        except ValueError:
            raise ValueError(f"Unknown migration timestamp: {from_timestamp}")

        if not migrations_to_apply:
            logger.info(f"Schema already at latest version: {from_timestamp}")
            return from_timestamp

        logger.info(f"Applying {len(migrations_to_apply)} migrations from {from_timestamp}")

    # Apply each migration in chronological order
    for timestamp in migrations_to_apply:
        logger.info(f"Applying migration: {timestamp}")
        migration_func = MIGRATIONS[timestamp]
        await migration_func(conn)

    latest_timestamp = migration_timestamps[-1]
    logger.info(f"All migrations applied successfully. Schema now at: {latest_timestamp}")
    return latest_timestamp
