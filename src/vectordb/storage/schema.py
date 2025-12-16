"""Database schema definitions for SQLite.

The current schema is defined by applying all migrations from version 0 to SCHEMA_VERSION.
See migrations.py for the actual schema creation logic.
"""

# Current schema version - increment when adding new migrations
SCHEMA_VERSION = 2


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
