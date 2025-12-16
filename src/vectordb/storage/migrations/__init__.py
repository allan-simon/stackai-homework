"""Database schema migrations.

See README.md for implementation details and rationale.
"""

import importlib
import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)

# Import migration functions for external use (e.g., in tests)
# Cannot use regular import syntax because module names start with digits
_mod1 = importlib.import_module(".2025_01_15_10_00_00_initial_schema", package=__package__)
migrate_2025_01_15_10_00_00_initial_schema = _mod1.migrate_2025_01_15_10_00_00_initial_schema

_mod2 = importlib.import_module(".2025_01_20_14_00_00_remove_count_columns", package=__package__)
migrate_2025_01_20_14_00_00_remove_count_columns = (
    _mod2.migrate_2025_01_20_14_00_00_remove_count_columns
)

_mod3 = importlib.import_module(".2025_12_17_02_00_00_add_idempotency_keys", package=__package__)
migrate_2025_12_17_02_00_00_add_idempotency_keys = (
    _mod3.migrate_2025_12_17_02_00_00_add_idempotency_keys
)


def _discover_migrations() -> dict[str, Callable[[aiosqlite.Connection], Awaitable[None]]]:
    """Auto-discover migration files and register them by timestamp.

    Scans this directory for files matching YYYY_MM_DD_HH_MM_SS_*.py and
    imports the migration function from each file.

    Returns:
        Dictionary mapping timestamps to migration functions, sorted chronologically
    """
    migrations: dict[str, Callable[[aiosqlite.Connection], Awaitable[None]]] = {}
    migrations_dir = Path(__file__).parent

    # Pattern to match migration files: YYYY_MM_DD_HH_MM_SS_description.py
    pattern = re.compile(r"^(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2})_.+\.py$")

    for file_path in sorted(migrations_dir.glob("*.py")):
        if file_path.name.startswith("_"):
            continue  # Skip __init__.py and other private files

        match = pattern.match(file_path.name)
        if not match:
            continue

        # Extract timestamp from filename (replace underscores with hyphens)
        file_timestamp = match.group(1).replace("_", "-")

        # Import the migration module
        module_name = f".{file_path.stem}"
        try:
            module = importlib.import_module(module_name, package=__package__)
        except ImportError as e:
            logger.warning(f"Failed to import migration {file_path.name}: {e}")
            continue

        # Find the migration function (starts with "migrate_")
        migration_func = None
        for attr_name in dir(module):
            if attr_name.startswith("migrate_"):
                migration_func = getattr(module, attr_name)
                break

        if migration_func is None:
            logger.warning(f"No migration function found in {file_path.name}")
            continue

        migrations[file_timestamp] = migration_func
        logger.debug(f"Registered migration: {file_timestamp} from {file_path.name}")

    return migrations


# Migrations registry: timestamp -> migration function (ordered dict)
# Auto-discovered from migration files in this directory
# Timestamps ensure unique IDs and avoid merge conflicts
# Migrations are applied in chronological order
MIGRATIONS: dict[str, Callable[[aiosqlite.Connection], Awaitable[None]]] = _discover_migrations()


async def apply_migrations(conn: aiosqlite.Connection, from_timestamp: str | None) -> str:
    """Apply all migrations after the given timestamp.

    Args:
        conn: Database connection
        from_timestamp: Last applied migration timestamp (None for fresh database)

    Returns:
        The timestamp of the last applied migration

    Raises:
        ValueError: If migrations are not in chronological order
    """
    migration_timestamps = list(MIGRATIONS.keys())

    if not migration_timestamps:
        raise ValueError("No migrations defined")

    # Find migrations to apply
    if from_timestamp is None:
        # Fresh database - apply all migrations
        migrations_to_apply = migration_timestamps
        logger.info(f"Applying all {len(migrations_to_apply)} migrations to fresh database")
    else:
        # Find migrations after from_timestamp
        try:
            last_index = migration_timestamps.index(from_timestamp)
            migrations_to_apply = migration_timestamps[last_index + 1 :]
        except ValueError:
            raise ValueError(f"Unknown migration timestamp: {from_timestamp}")

        if not migrations_to_apply:
            logger.info(f"Schema already at latest version: {from_timestamp}")
            return from_timestamp

        logger.info(f"Applying {len(migrations_to_apply)} migrations from {from_timestamp}")

    # Apply each migration in chronological order
    for timestamp in migrations_to_apply:
        logger.info(f"Applying migration: {timestamp}")
        migration_func = MIGRATIONS[timestamp]
        await migration_func(conn)

    latest_timestamp = migration_timestamps[-1]
    logger.info(f"All migrations applied successfully. Schema now at: {latest_timestamp}")
    return latest_timestamp


__all__ = [
    "MIGRATIONS",
    "apply_migrations",
    "migrate_2025_01_15_10_00_00_initial_schema",
    "migrate_2025_01_20_14_00_00_remove_count_columns",
]
