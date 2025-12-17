"""Initial schema migration with count columns.

Timestamp: 2025-01-15-10-00-00

Creates all base tables with document_count and chunk_count columns in libraries.
These will be removed in migration 2025-01-20-14-00-00.
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate_2025_01_15_10_00_00_initial_schema(conn: aiosqlite.Connection) -> None:
    """Create initial schema with count columns.

    Creates:
    - _schema_metadata: Version tracking table
    - libraries: Library definitions (with count columns)
    - documents: Document storage
    - chunks: Vector chunks with offset-based content extraction
    - index_snapshots: Persisted index state
    - Performance indexes on foreign keys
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
    start_offset INTEGER NOT NULL DEFAULT 0,  -- Character offset in document
    end_offset INTEGER NOT NULL DEFAULT 0,    -- End character offset in document
    content TEXT,                              -- Optional, for backward compatibility
    vector BLOB NOT NULL,                      -- Packed float array
    metadata TEXT NOT NULL,                    -- JSON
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
