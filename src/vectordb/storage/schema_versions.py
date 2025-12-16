"""Helper to build schemas at specific timestamps from migrations.

Schemas are built by applying migrations sequentially. This ensures
tests use the same SQL as production and avoids duplication.
"""

import aiosqlite

from .migrations import MIGRATIONS


async def create_database_at_timestamp(db_path: str, target_timestamp: str) -> None:
    """Create a database at a specific migration timestamp.

    Args:
        db_path: Path to database file
        target_timestamp: Desired migration timestamp (e.g., "2025-01-15-10-00-00")

    Raises:
        ValueError: If target timestamp is invalid
    """
    migration_timestamps = list(MIGRATIONS.keys())

    if target_timestamp not in migration_timestamps:
        raise ValueError(
            f"Timestamp {target_timestamp} does not exist. "
            f"Available: {', '.join(migration_timestamps)}"
        )

    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("PRAGMA foreign_keys = ON")

        # Apply migrations up to and including target_timestamp
        for timestamp in migration_timestamps:
            migration_func = MIGRATIONS[timestamp]
            await migration_func(conn)

            if timestamp == target_timestamp:
                break

        await conn.commit()
