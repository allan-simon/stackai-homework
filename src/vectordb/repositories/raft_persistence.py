"""Raft persistence repository for storing Raft state to SQLite.

This repository implements persistence for the Raft consensus algorithm's
persistent state as specified in the Raft paper. According to the paper,
these fields MUST be persisted to stable storage before responding to RPCs:
- current_term: Latest term server has seen
- voted_for: CandidateId that received vote in current term (None if none)
- log: Log entries (each entry contains command for state machine, term when entry was received)

This ensures correctness after crashes and restarts.
"""

import json
import logging
from datetime import datetime
from typing import Any

from ..clustering.raft_state import LogEntry
from ..storage.database import Database

logger = logging.getLogger(__name__)


class RaftPersistenceRepository:
    """Repository for persisting Raft state to SQLite.

    This repository provides atomic operations for loading and saving
    Raft persistent state. All operations are thread-safe and use
    transactions to ensure consistency.
    """

    def __init__(self, db: Database, node_id: str):
        """Initialize the Raft persistence repository.

        Args:
            db: Database instance for connection management
            node_id: ID of this Raft node
        """
        self.db = db
        self.node_id = node_id

    async def load_state(self) -> tuple[int, str | None]:
        """Load current_term and voted_for from disk.

        Returns:
            Tuple of (current_term, voted_for)
            - current_term defaults to 0 if not found
            - voted_for defaults to None if not found
        """
        sql = "SELECT current_term, voted_for FROM raft_state WHERE node_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (self.node_id,))
            row = await cursor.fetchone()

            if row is None:
                logger.info(f"Node {self.node_id}: No persisted state found, starting fresh")
                return (0, None)

            current_term = row["current_term"]
            voted_for = row["voted_for"]
            logger.info(
                f"Node {self.node_id}: Loaded state - "
                f"current_term={current_term}, voted_for={voted_for}"
            )
            return (current_term, voted_for)

    async def save_state(self, current_term: int, voted_for: str | None) -> None:
        """Save current_term and voted_for to disk.

        This must be called before responding to RequestVote RPCs to ensure
        correctness after crashes.

        Args:
            current_term: Current term number
            voted_for: Candidate ID that received vote in this term (None if none)
        """
        sql = """
            INSERT INTO raft_state (node_id, current_term, voted_for, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(node_id) DO UPDATE SET
                current_term = excluded.current_term,
                voted_for = excluded.voted_for,
                updated_at = excluded.updated_at
        """
        params = (self.node_id, current_term, voted_for, datetime.now().isoformat())

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        logger.debug(
            f"Node {self.node_id}: Saved state - "
            f"current_term={current_term}, voted_for={voted_for}"
        )

    async def load_log(self) -> list[LogEntry]:
        """Load all log entries from disk.

        Returns:
            List of LogEntry objects, ordered by log_index
        """
        sql = """
            SELECT log_index, term, command_type, command
            FROM raft_log
            WHERE node_id = ?
            ORDER BY log_index ASC
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (self.node_id,))
            rows = await cursor.fetchall()

            log_entries = []
            for row in rows:
                entry = LogEntry(
                    term=row["term"],
                    index=row["log_index"],
                    command=json.loads(row["command"]),
                    command_type=row["command_type"],
                )
                log_entries.append(entry)

            logger.info(f"Node {self.node_id}: Loaded {len(log_entries)} log entries from disk")
            return log_entries

    async def append_log_entry(self, entry: LogEntry) -> None:
        """Append a single log entry to disk.

        This must be called before responding to AppendEntries RPCs.

        Args:
            entry: Log entry to append
        """
        sql = """
            INSERT INTO raft_log (node_id, log_index, term, command_type, command, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """
        params = (
            self.node_id,
            entry.index,
            entry.term,
            entry.command_type,
            json.dumps(entry.command),
            datetime.now().isoformat(),
        )

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        logger.debug(
            f"Node {self.node_id}: Appended log entry at index {entry.index} "
            f"(term={entry.term}, command_type={entry.command_type})"
        )

    async def append_log_entries(self, entries: list[LogEntry]) -> None:
        """Append multiple log entries to disk in a single transaction.

        This is more efficient than calling append_log_entry multiple times.

        Args:
            entries: List of log entries to append
        """
        if not entries:
            return

        sql = """
            INSERT INTO raft_log (node_id, log_index, term, command_type, command, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """

        params_list = [
            (
                self.node_id,
                entry.index,
                entry.term,
                entry.command_type,
                json.dumps(entry.command),
                datetime.now().isoformat(),
            )
            for entry in entries
        ]

        async with self.db.connection() as conn:
            await conn.executemany(sql, params_list)
            await conn.commit()

        logger.debug(f"Node {self.node_id}: Appended {len(entries)} log entries")

    async def truncate_log(self, from_index: int) -> None:
        """Delete all log entries from from_index onwards.

        This is used when a follower's log conflicts with the leader's log.
        According to Raft, if an existing entry conflicts with a new one
        (same index but different terms), delete the existing entry and all
        that follow it.

        Args:
            from_index: Delete all entries with log_index >= from_index
        """
        sql = "DELETE FROM raft_log WHERE node_id = ? AND log_index >= ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (self.node_id, from_index))
            await conn.commit()
            deleted_count = cursor.rowcount

        logger.info(
            f"Node {self.node_id}: Truncated log from index {from_index} "
            f"(deleted {deleted_count} entries)"
        )

    async def get_last_log_index(self) -> int:
        """Get the index of the last log entry.

        Returns:
            Last log index, or 0 if log is empty
        """
        sql = "SELECT MAX(log_index) FROM raft_log WHERE node_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (self.node_id,))
            row = await cursor.fetchone()

            # If no entries, MAX returns None
            last_index = row[0] if row and row[0] is not None else 0
            return int(last_index)

    async def get_log_entry(self, index: int) -> LogEntry | None:
        """Get a specific log entry by index.

        Args:
            index: Log index to retrieve

        Returns:
            LogEntry if found, None otherwise
        """
        sql = """
            SELECT log_index, term, command_type, command
            FROM raft_log
            WHERE node_id = ? AND log_index = ?
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (self.node_id, index))
            row = await cursor.fetchone()

            if row is None:
                return None

            return LogEntry(
                term=row["term"],
                index=row["log_index"],
                command=json.loads(row["command"]),
                command_type=row["command_type"],
            )

    async def clear_all(self) -> None:
        """Clear all persisted state for this node.

        WARNING: This deletes all data for this node. Only use for testing.
        """
        async with self.db.connection() as conn:
            await conn.execute("DELETE FROM raft_state WHERE node_id = ?", (self.node_id,))
            await conn.execute("DELETE FROM raft_log WHERE node_id = ?", (self.node_id,))
            await conn.commit()

        logger.warning(f"Node {self.node_id}: Cleared all persisted state")
