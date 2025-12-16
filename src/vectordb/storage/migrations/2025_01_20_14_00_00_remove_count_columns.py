"""Remove count columns from libraries table.

Timestamp: 2025-01-20-14-00-00

Removes obsolete document_count and chunk_count columns from libraries table.
Counts are now calculated dynamically via SQL subqueries in the repository layer.

This migration uses the SQLite workaround for dropping columns (create new table,
copy data, drop old, rename). See: https://www.sqlite.org/lang_altertable.html
Section 7: "Making Other Kinds Of Table Schema Changes"
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate_2025_01_20_14_00_00_remove_count_columns(conn: aiosqlite.Connection) -> None:
    """Remove count columns from libraries table.

    Uses the official SQLite 12-step workaround for dropping columns:
    1. Create new table without count columns
    2. Copy data from old table (excluding count columns)
    3. Drop old table
    4. Rename new table to original name

    This is necessary because SQLite's ALTER TABLE DROP COLUMN has limitations
    and may not work for columns that are part of constraints or referenced elsewhere.
    """
    logger.info("Applying migration: 2025-01-20-14-00-00 (remove count columns)")

    # Step 1: Create new table without count columns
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

    # Step 2: Copy data (excluding count columns)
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

    # Step 3: Drop old table
    await conn.execute("DROP TABLE libraries")

    # Step 4: Rename new table
    await conn.execute("ALTER TABLE libraries_new RENAME TO libraries")

    await conn.commit()

    logger.info("Migration 2025-01-20-14-00-00 completed successfully")
