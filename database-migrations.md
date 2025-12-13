# Database Migrations

## Current Approach: In-Code Migrations (Option 1)

We use a simple, lightweight migration system that keeps migration logic in code. This is Pythonic, maintainable, and suitable for most use cases.

### How It Works

1. **Schema Version Tracking**: The `SCHEMA_VERSION` constant in `src/vectordb/storage/schema.py` tracks the current schema version
2. **Version Storage**: The `_schema_metadata` table stores the current database version
3. **Automatic Migration**: On database initialization, any pending migrations are applied automatically

### Adding a New Migration

When you need to modify the database schema:

1. **Add the migration SQL** to the `MIGRATIONS` dictionary in `schema.py`:

```python
# In src/vectordb/storage/schema.py

SCHEMA_VERSION = 3  # Increment this

MIGRATIONS = {
    1: "ALTER TABLE libraries ADD COLUMN is_active INTEGER DEFAULT 1",
    2: "CREATE INDEX idx_documents_created_at ON documents(created_at)",
    3: "ALTER TABLE chunks ADD COLUMN embedding_model TEXT",
}
```

2. **Increment `SCHEMA_VERSION`** to match the highest migration number

3. **That's it!** The next time the application starts, migrations will run automatically

### Migration Execution

Migrations are applied in order during database initialization:

```python
# Pseudocode from database.py
current_version = get_current_version_from_db()  # e.g., 1
target_version = SCHEMA_VERSION                   # e.g., 3

# Apply migrations 2 and 3
for version in range(current_version + 1, target_version + 1):
    execute(MIGRATIONS[version])

update_version_in_db(target_version)
```

### Best Practices

1. **Never modify existing migrations** - always add new ones
2. **Make migrations idempotent when possible** - use `IF NOT EXISTS`, `IF EXISTS`, etc.
3. **Test migrations** - add tests that verify migration from previous versions
4. **Keep migrations simple** - one logical change per migration
5. **Document breaking changes** - add comments explaining why the migration is needed

### Example Migration Patterns

```python
MIGRATIONS = {
    # Add a column with default value (safe)
    1: "ALTER TABLE libraries ADD COLUMN is_active INTEGER DEFAULT 1",

    # Add an index (safe, improves performance)
    2: "CREATE INDEX IF NOT EXISTS idx_documents_created_at ON documents(created_at)",

    # Add a new table (safe)
    3: """
        CREATE TABLE IF NOT EXISTS library_stats (
            library_id TEXT PRIMARY KEY,
            last_indexed_at TEXT,
            FOREIGN KEY (library_id) REFERENCES libraries(library_id) ON DELETE CASCADE
        )
    """,

    # Modify data (needs careful testing)
    4: "UPDATE libraries SET index_type = 'flat' WHERE index_type IS NULL",
}
```

### Testing Migrations

Always test migrations with existing data:

```python
async def test_migration_from_v1_to_v2(tmp_path):
    """Test migration from version 1 to version 2."""
    db = Database(tmp_path / "test.db")

    # Set up database at version 1
    # ... create tables as they were in v1 ...

    # Run migration by initializing with new schema
    await db.initialize()

    # Verify migration succeeded
    async with db.connection() as conn:
        # Check new column exists
        cursor = await conn.execute("PRAGMA table_info(libraries)")
        columns = [row[1] for row in await cursor.fetchall()]
        assert "is_active" in columns
```

## Future: File-Based Migrations (Option 2)

If the number of migrations grows large (10+), we can migrate to a file-based system:

```
src/vectordb/storage/migrations/
    001_initial_schema.sql
    002_add_library_status.sql
    003_add_document_indexes.sql
    004_add_chunk_metadata.sql
```

**Benefits of file-based approach:**
- Better organization for many migrations
- Easier to review in version control
- Can be shared/reused across environments
- Clearer history of schema changes

**Migration path:**
1. Create `migrations/` directory
2. Convert existing `MIGRATIONS` dict entries to numbered SQL files
3. Update `database.py` to read and execute files instead of dict
4. Keep the same version tracking mechanism

The core migration logic (version tracking, sequential execution) remains the same - only the storage format changes.

## Why Not Use a Migration Tool?

We're not using tools like Alembic or Yoyo because:

1. **Simplicity**: Our schema is straightforward - 3 core tables
2. **Control**: Direct SQL gives us full control over performance-critical operations
3. **No magic**: Explicit migrations are easier to understand and debug
4. **Pythonic**: Keeping it simple follows Python's "explicit is better than implicit"

If the project grows significantly, we can reevaluate this decision.
