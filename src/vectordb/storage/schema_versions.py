"""Helper to build schemas at specific versions from migrations.

Schemas are built by applying migrations sequentially. This ensures
tests use the same SQL as production and avoids duplication.
"""

import aiosqlite

from .migrations import MIGRATIONS


async def create_database_at_version(db_path: str, target_version: int) -> None:
    """Create a database at a specific schema version.

    Args:
        db_path: Path to database file
        target_version: Desired schema version (0, 1, 2, ...)

    Raises:
        ValueError: If target version is invalid
    """
    if target_version < 0:
        raise ValueError(f"Invalid version {target_version}. Must be >= 0")

    if target_version > len(MIGRATIONS):
        raise ValueError(
            f"Version {target_version} does not exist. " f"Available versions: 0-{len(MIGRATIONS)}"
        )

    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("PRAGMA foreign_keys = ON")

        # Apply migrations from 0 to target_version
        for version in range(target_version):
            migration_func = MIGRATIONS[version]
            await migration_func(conn)

        await conn.commit()
