"""Database schema migrations.

Each migration is a function that takes a database connection and applies
changes to bring the schema from version N to N+1.
"""

import logging
from collections.abc import Awaitable, Callable

import aiosqlite

logger = logging.getLogger(__name__)

# Type alias for migration functions
Migration = Callable[[aiosqlite.Connection], Awaitable[None]]


async def migrate_v1_to_v2(conn: aiosqlite.Connection) -> None:
    """Migrate from schema version 1 to 2.

    Removes obsolete document_count and chunk_count columns from libraries table.
    These counts are now calculated dynamically via SQL subqueries.

    Args:
        conn: Database connection
    """
    logger.info("Applying migration: v1 -> v2 (remove count columns)")

    # SQLite doesn't support DROP COLUMN directly, so we need to:
    # 1. Create new table without the columns
    # 2. Copy data
    # 3. Drop old table
    # 4. Rename new table

    # Create new libraries table without count columns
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

    # Copy data from old table (excluding count columns)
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

    # Drop old table
    await conn.execute("DROP TABLE libraries")

    # Rename new table
    await conn.execute("ALTER TABLE libraries_new RENAME TO libraries")

    await conn.commit()
    logger.info("Migration v1 -> v2 completed successfully")


# Registry of all migrations (version -> migration function)
# Version N migration brings schema from version N to N+1
MIGRATIONS: dict[int, Migration] = {
    1: migrate_v1_to_v2,
}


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
        if version not in MIGRATIONS:
            raise ValueError(f"No migration available from version {version} to {version + 1}")

        logger.info(f"Applying migration: {version} -> {version + 1}")
        await MIGRATIONS[version](conn)

    logger.info(f"All migrations applied successfully. Schema now at version {to_version}")
