"""Database schema definitions for SQLite."""

# SQL schema version - increment when making schema changes
SCHEMA_VERSION = 3  # Added idempotency_keys table for preventing duplicate operations

# Schema initialization SQL statements
SCHEMA_SQL = """
-- Metadata table to track schema version
CREATE TABLE IF NOT EXISTS _schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Libraries table
CREATE TABLE IF NOT EXISTS libraries (
    library_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    vector_dimension INTEGER NOT NULL,
    index_type TEXT NOT NULL CHECK(index_type IN ('flat', 'ivf', 'hnsw')),
    index_config TEXT NOT NULL,  -- JSON
    metadata TEXT NOT NULL,      -- JSON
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
    metadata TEXT NOT NULL,  -- JSON
    chunk_ids TEXT NOT NULL, -- JSON array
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

-- Index snapshots table for persistence
CREATE TABLE IF NOT EXISTS index_snapshots (
    library_id TEXT PRIMARY KEY,
    index_type TEXT NOT NULL CHECK(index_type IN ('flat', 'ivf', 'hnsw')),
    index_state BLOB NOT NULL,   -- Serialized index state (pickle)
    version INTEGER NOT NULL,     -- Snapshot version for tracking
    created_at TEXT NOT NULL,
    FOREIGN KEY (library_id) REFERENCES libraries(library_id) ON DELETE CASCADE
);

-- Idempotency keys table for preventing duplicate operations
CREATE TABLE IF NOT EXISTS idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    operation_type TEXT NOT NULL CHECK(operation_type IN ('create_document', 'create_chunk', 'create_library')),
    resource_id TEXT NOT NULL,    -- document_id, chunk_id, or library_id
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL      -- TTL: 24 hours by default
);

-- Indexes for better query performance
CREATE INDEX IF NOT EXISTS idx_documents_library_id ON documents(library_id);
CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks(document_id);
CREATE INDEX IF NOT EXISTS idx_idempotency_expires ON idempotency_keys(expires_at);
CREATE INDEX IF NOT EXISTS idx_idempotency_resource ON idempotency_keys(operation_type, resource_id);
"""


def get_schema_version_sql() -> str:
    """Get SQL to retrieve the current schema version.

    Returns:
        SQL query string
    """
    return "SELECT value FROM _schema_metadata WHERE key = 'schema_version'"


def set_schema_version_sql(version: int) -> tuple[str, tuple[str, str]]:
    """Get SQL to set the schema version.

    Args:
        version: Schema version to set

    Returns:
        Tuple of (SQL query string, parameters)
    """
    return (
        "INSERT OR REPLACE INTO _schema_metadata (key, value) VALUES (?, ?)",
        ("schema_version", str(version)),
    )
