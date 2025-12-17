"""Add Raft persistence tables.

Timestamp: 2025-12-17-11-30-00

Creates tables for persisting Raft state:
- raft_state: Persistent state (current_term, voted_for) per node
- raft_log: Log entries per node
"""

import logging

import aiosqlite

logger = logging.getLogger(__name__)


async def migrate_2025_12_17_11_30_00_add_raft_persistence(conn: aiosqlite.Connection) -> None:
    """Create Raft persistence tables.

    Creates:
    - raft_state: Stores current_term and voted_for for each node
    - raft_log: Stores log entries with term, index, command_type, and command
    """
    logger.info("Applying migration: 2025-12-17-11-30-00 (add Raft persistence)")

    await conn.executescript(
        """
-- Raft persistent state table
-- Stores current_term and voted_for for each node
-- Should have exactly one row per node_id
CREATE TABLE IF NOT EXISTS raft_state (
    node_id TEXT PRIMARY KEY,
    current_term INTEGER NOT NULL DEFAULT 0,
    voted_for TEXT,
    updated_at TEXT NOT NULL
);

-- Raft log entries table
-- Stores log entries for each node with term, index, command_type, and command
-- Primary key is (node_id, log_index) to support efficient queries
CREATE TABLE IF NOT EXISTS raft_log (
    node_id TEXT NOT NULL,
    log_index INTEGER NOT NULL,
    term INTEGER NOT NULL,
    command_type TEXT NOT NULL,
    command TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (node_id, log_index)
);

-- Index for efficient log queries
CREATE INDEX IF NOT EXISTS idx_raft_log_node_id ON raft_log(node_id);
"""
    )

    logger.info("Migration 2025-12-17-11-30-00 completed successfully")
