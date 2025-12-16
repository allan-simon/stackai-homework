"""Database connection and initialization for SQLite."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

import aiosqlite

from .migrations import apply_migrations
from .schema import SCHEMA_SQL, SCHEMA_VERSION, get_schema_version_sql, set_schema_version_sql

logger = logging.getLogger(__name__)


class Database:
    """SQLite database connection manager.

    Handles database initialization, connection management, and schema versioning.
    """

    def __init__(self, db_path: str | Path):
        """Initialize the database manager.

        Args:
            db_path: Path to the SQLite database file
        """
        self.db_path = Path(db_path)
        self._initialized = False

    async def initialize(self) -> None:
        """Initialize the database schema.

        Creates all tables and sets up indexes if they don't exist.
        Also handles schema migrations based on version tracking.
        """
        if self._initialized:
            return

        # Ensure parent directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        async with aiosqlite.connect(self.db_path) as db:
            # Enable WAL mode for concurrent access
            await db.execute("PRAGMA journal_mode=WAL")

            # Enable foreign key constraints
            await db.execute("PRAGMA foreign_keys = ON")

            # Execute schema creation
            await db.executescript(SCHEMA_SQL)

            # Check current schema version
            try:
                cursor = await db.execute(get_schema_version_sql())
                row = await cursor.fetchone()
                current_version = int(row[0]) if row else 0
            except (aiosqlite.OperationalError, TypeError):
                # Table doesn't exist or is empty - this is first initialization
                current_version = 0

            # Apply migrations if needed
            if current_version != SCHEMA_VERSION:
                if current_version > 0:
                    # Apply migrations from current to target version
                    logger.info(
                        f"Migrating schema from version {current_version} to {SCHEMA_VERSION}"
                    )
                    await apply_migrations(db, current_version, SCHEMA_VERSION)

                # Update schema version
                sql, params = set_schema_version_sql(SCHEMA_VERSION)
                await db.execute(sql, params)
                logger.info(f"Schema version updated from {current_version} to {SCHEMA_VERSION}")

            await db.commit()

        self._initialized = True
        logger.info(f"Database initialized at {self.db_path}")

    @asynccontextmanager
    async def connection(self) -> AsyncGenerator[aiosqlite.Connection, None]:
        """Get a database connection as an async context manager.

        Yields:
            Database connection

        Example:
            async with db.connection() as conn:
                cursor = await conn.execute("SELECT * FROM libraries")
                rows = await cursor.fetchall()
        """
        if not self._initialized:
            await self.initialize()

        async with aiosqlite.connect(self.db_path) as conn:
            # Enable WAL mode for concurrent access
            await conn.execute("PRAGMA journal_mode=WAL")

            # Enable foreign key constraints
            await conn.execute("PRAGMA foreign_keys = ON")

            # Enable row factory for easier data access
            conn.row_factory = aiosqlite.Row
            yield conn

    async def close(self) -> None:
        """Close database connections and clean up.

        Note: Individual connections are managed by context managers,
        this is mainly for cleanup if needed in the future.
        """
        logger.info("Database connections closed")

    async def reset(self) -> None:
        """Reset the database by deleting the file and reinitializing.

        WARNING: This will delete all data. Use only for testing.
        """
        if self.db_path.exists():
            self.db_path.unlink()
            logger.warning(f"Database deleted at {self.db_path}")

        self._initialized = False
        await self.initialize()


# Global database instance (will be initialized by the application)
_db: Database | None = None


def get_database() -> Database:
    """Get the global database instance.

    Returns:
        Database instance

    Raises:
        RuntimeError: If database has not been initialized
    """
    if _db is None:
        raise RuntimeError("Database not initialized. Call initialize_database() first.")
    return _db


def initialize_database(db_path: str | Path) -> Database:
    """Initialize the global database instance.

    Args:
        db_path: Path to the SQLite database file

    Returns:
        Initialized Database instance
    """
    global _db
    _db = Database(db_path)
    return _db
