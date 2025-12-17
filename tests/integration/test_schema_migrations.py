"""Integration tests for database schema migrations."""

import aiosqlite

from vectordb.storage.database import Database
from vectordb.storage.migrations import MIGRATIONS, apply_migrations


def get_latest_migration_timestamp() -> str:
    """Get the latest migration timestamp dynamically.

    This prevents test brittleness - tests don't need updating when new migrations are added.
    """
    return max(MIGRATIONS.keys())


class TestSchemaMigrations:
    """Test suite for schema migrations."""

    async def test_migration_v1_to_v2_removes_count_columns(self, tmp_path):
        """Test that migration from v1 to v2 removes document_count and chunk_count columns."""
        # Create a v1 schema database manually
        db_path = tmp_path / "test_migration.db"

        async with aiosqlite.connect(db_path) as conn:
            # Enable foreign keys
            await conn.execute("PRAGMA foreign_keys = ON")

            # Create v1 schema with count columns
            await conn.execute(
                """
                CREATE TABLE libraries (
                    library_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    vector_dimension INTEGER NOT NULL,
                    index_type TEXT NOT NULL,
                    index_config TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    document_count INTEGER NOT NULL DEFAULT 0,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )

            # Insert test data
            await conn.execute(
                """
                INSERT INTO libraries (
                    library_id, name, description, vector_dimension,
                    index_type, index_config, metadata,
                    document_count, chunk_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "lib-1",
                    "Test Library",
                    "Test Description",
                    768,
                    "flat",
                    "{}",
                    "{}",
                    5,
                    42,
                    "2025-01-01T00:00:00Z",
                ),
            )

            await conn.commit()

            # Verify v1 schema has count columns
            cursor = await conn.execute("PRAGMA table_info(libraries)")
            columns = [row[1] for row in await cursor.fetchall()]
            assert "document_count" in columns
            assert "chunk_count" in columns

            # Apply migration from first timestamp (v1) onward
            await apply_migrations(conn, from_timestamp="2025-01-15-10-00-00")

            # Verify v2 schema does NOT have count columns
            cursor = await conn.execute("PRAGMA table_info(libraries)")
            columns = [row[1] for row in await cursor.fetchall()]
            assert "document_count" not in columns
            assert "chunk_count" not in columns

            # Verify data is preserved (count columns excluded)
            cursor = await conn.execute("SELECT * FROM libraries WHERE library_id = ?", ("lib-1",))
            row = await cursor.fetchone()
            assert row is not None

            # Verify we can still access the library data
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute("SELECT * FROM libraries WHERE library_id = ?", ("lib-1",))
            row = await cursor.fetchone()
            assert row["library_id"] == "lib-1"
            assert row["name"] == "Test Library"
            assert row["vector_dimension"] == 768

    async def test_database_auto_migration_on_init(self, tmp_path):
        """Test that Database.initialize() automatically applies migrations."""
        db_path = tmp_path / "test_auto_migration.db"

        # Create a v1 schema database manually
        async with aiosqlite.connect(db_path) as conn:
            await conn.execute("PRAGMA foreign_keys = ON")

            # Create metadata table
            await conn.execute(
                """
                CREATE TABLE _schema_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

            # Set version to first migration timestamp (v1)
            await conn.execute(
                "INSERT INTO _schema_metadata (key, value) VALUES (?, ?)",
                ("schema_version", "2025-01-15-10-00-00"),
            )

            # Create v1 libraries table with count columns
            await conn.execute(
                """
                CREATE TABLE libraries (
                    library_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    vector_dimension INTEGER NOT NULL,
                    index_type TEXT NOT NULL,
                    index_config TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    document_count INTEGER NOT NULL DEFAULT 0,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )

            await conn.commit()

        # Initialize Database - should trigger migration
        db = Database(db_path)
        await db.initialize()

        # Verify migration was applied
        async with aiosqlite.connect(db_path) as conn:
            # Check schema version is now the latest timestamp
            cursor = await conn.execute(
                "SELECT value FROM _schema_metadata WHERE key = 'schema_version'"
            )
            row = await cursor.fetchone()
            assert row[0] == get_latest_migration_timestamp()

            # Verify count columns are gone
            cursor = await conn.execute("PRAGMA table_info(libraries)")
            columns = [row[1] for row in await cursor.fetchall()]
            assert "document_count" not in columns
            assert "chunk_count" not in columns

    async def test_no_migration_needed_for_fresh_database(self, tmp_path):
        """Test that fresh databases (version 0) skip migrations and go directly to current schema."""
        db_path = tmp_path / "test_fresh.db"

        # Initialize fresh database
        db = Database(db_path)
        await db.initialize()

        # Verify schema is at latest version without count columns
        async with aiosqlite.connect(db_path) as conn:
            # Check schema version is latest timestamp
            cursor = await conn.execute(
                "SELECT value FROM _schema_metadata WHERE key = 'schema_version'"
            )
            row = await cursor.fetchone()
            assert row[0] == get_latest_migration_timestamp()

            # Verify count columns don't exist (fresh v2 schema)
            cursor = await conn.execute("PRAGMA table_info(libraries)")
            columns = [row[1] for row in await cursor.fetchall()]
            assert "document_count" not in columns
            assert "chunk_count" not in columns
