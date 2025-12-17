"""Database schema version helpers for SQLite.

The current schema version is tracked as a timestamp (YYYY-MM-DD-HH-MM-SS).
See migrations/ directory for the actual schema creation logic.
"""


def get_schema_version_sql() -> str:
    """Get SQL to retrieve the current schema timestamp.

    Returns:
        SQL query string
    """
    return "SELECT value FROM _schema_metadata WHERE key = 'schema_version'"


def set_schema_version_sql(timestamp: str) -> tuple[str, tuple[str, str]]:
    """Get SQL to set the schema version timestamp.

    Args:
        timestamp: Migration timestamp in format YYYY-MM-DD-HH-MM-SS

    Returns:
        Tuple of (SQL query string, parameters)
    """
    return (
        "INSERT OR REPLACE INTO _schema_metadata (key, value) VALUES (?, ?)",
        ("schema_version", timestamp),
    )
