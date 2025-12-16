"""Database schema migrations.

Each migration is an async function that takes a connection and applies
changes to bring the schema from version N to N+1.
"""

import logging
from collections.abc import Awaitable, Callable

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate_v0_to_v1(conn: aiosqlite.Connection) -> None:
    """Migrate from version 0 to 1: Create initial schema.

    Creates the base schema with count columns (later removed in v2).
    """
    logger.info("Applying migration: v0 -> v1 (initial schema)")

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

    logger.info("Migration v0 -> v1 completed successfully")


async def migrate_v1_to_v2(conn: aiosqlite.Connection) -> None:
    """Migrate from version 1 to 2: Remove count columns.

    Removes obsolete document_count and chunk_count columns from libraries.
    Counts are now calculated dynamically via SQL subqueries.
    """
    logger.info("Applying migration: v1 -> v2 (remove count columns)")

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

    logger.info("Migration v1 -> v2 completed successfully")


# Migrations array: all async functions
# Index 0 = migration from version 0 to 1
# Index 1 = migration from version 1 to 2, etc.
MIGRATIONS: list[Callable[[aiosqlite.Connection], Awaitable[None]]] = [
    migrate_v0_to_v1,
    migrate_v1_to_v2,
]


async def apply_migrations(conn: aiosqlite.Connection, from_version: int, to_version: int) -> None:
    """Apply all migrations from one version to another.

    Args:
        conn: Database connection
        from_version: Current schema version
        to_version: Target schema version

    Raises:
        ValueError: If migration path is not available
    """
    if from_version == to_version:
        return

    if from_version > to_version:
        raise ValueError(f"Cannot downgrade from version {from_version} to {to_version}")

    logger.info(f"Applying migrations from version {from_version} to {to_version}")

    # Apply each migration in sequence
    for version in range(from_version, to_version):
        if version >= len(MIGRATIONS):
            raise ValueError(f"No migration available from version {version} to {version + 1}")

        logger.info(f"Applying migration: {version} -> {version + 1}")
        migration_func = MIGRATIONS[version]
        await migration_func(conn)

    logger.info(f"All migrations applied successfully. Schema now at version {to_version}")
