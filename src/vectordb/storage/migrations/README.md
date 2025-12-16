# Database Migrations

This directory contains database schema migrations for the vector database.

## Why We Built Our Own Migration System

We evaluated popular Python migration libraries (Alembic, Yoyo, sqlite-migrate) but chose to implement a custom solution for the following reasons:

### 1. No Heavy Dependencies
**Alembic** requires SQLAlchemy, which is a heavyweight ORM that doesn't match our architecture. We use raw `aiosqlite`, not an ORM, and adding SQLAlchemy would be unnecessary complexity.

### 2. Native Async Support
Most migration libraries (Yoyo, sqlite-migrate) don't have native `async`/`await` support. They would require wrapping in thread executors or `asyncio.run()`, adding complexity and impedance mismatch with our async codebase.

### 3. Simplicity
Our needs are straightforward: run SQL migrations in order. Adding a full-featured migration library would be overkill for our use case. Our custom solution is ~200 lines of clear, maintainable code.

### 4. Perfect Fit
Our custom solution integrates seamlessly with our existing async aiosqlite setup without any impedance mismatch. No adapters, no workarounds, just clean async functions.

### 5. Full Control
We have full control over migration behavior, including:
- Two-phase migration safety checks for distributed systems (Raft cluster compatibility)
- Custom validation logic
- Timestamp-based versioning to avoid merge conflicts

### 6. Database Readiness
The database is only marked as "ready" after all migrations complete, ensuring atomicity. This is critical for distributed systems where nodes must coordinate schema changes.

## References

- [SQLite ALTER TABLE Documentation](https://www.sqlite.org/lang_altertable.html) - Official workaround for dropping columns
- [Alembic Documentation](https://alembic.sqlalchemy.org/) - Full-featured migrations (requires SQLAlchemy)
- [Yoyo Migrations](https://ollycope.com/software/yoyo/latest/) - Lightweight migrations (no async support)

## How It Works

### Timestamp-Based IDs

Migrations are named with timestamps (`YYYY-MM-DD-HH-MM-SS`) and applied in chronological order.

**Why timestamps instead of sequential numbers?**

This might feel hackish or unnecessary at first, but it solves a real problem in team environments:

**Problem with sequential IDs** (like older Django migrations):
```
Developer A (feature branch):  0003_add_users.py
Developer B (another branch):  0003_add_products.py
→ Merge conflict! Both created migration #3
```

**Solution with timestamp IDs**:
```
Developer A (feature branch):  2025_01_15_10_30_00_add_users.py
Developer B (another branch):  2025_01_15_14_45_00_add_products.py
→ No conflict! Different filenames, both migrations coexist
```

**Three features work together to eliminate conflicts:**

1. **Timestamp IDs**: Each developer gets a unique migration ID based on when they created it
2. **Separate files**: Each migration is its own file (no shared file to conflict on)
3. **Auto-discovery**: No manual registration dict that would conflict during merge

Together, these mean:
- Developer A adds `2025_01_15_10_30_00_add_users.py` on their branch
- Developer B adds `2025_01_15_14_45_00_add_products.py` on their branch
- Developer C adds `2025_01_15_16_20_00_add_orders.py` on yet another branch
- When branches merge: Git just adds all files, no conflicts!
- Migrations run in timestamp order automatically
- **Zero coordination needed** - each developer works independently

Without this (sequential IDs + manual registration):
- Both devs would edit the same migration dict → merge conflict
- Both devs might use the same sequence number → filename conflict

This is the same pattern used by modern migration systems (Django 1.10+, Rails, etc.) for good reason.

### Migration Files
Each migration is a Python file in this directory containing an async function:
```python
async def migrate_YYYY_MM_DD_HH_MM_SS_description(conn: aiosqlite.Connection) -> None:
    """Migration description."""
    # Execute SQL statements
    await conn.execute("CREATE TABLE ...")
    await conn.commit()
```

### Discovery and Registration
The `__init__.py` file automatically discovers all migration files by timestamp and registers them in order. The `apply_migrations()` function executes pending migrations.

### Version Tracking
The current schema version is stored as a timestamp string in the `_schema_metadata` table:
```sql
CREATE TABLE _schema_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT INTO _schema_metadata VALUES ('schema_version', '2025-01-20-14-00-00');
```

### Atomic Execution
All migrations run in a transaction and block database initialization until complete. This ensures the database is never in a partially-migrated state.

## Adding a New Migration

1. Create a new file: `YYYY_MM_DD_HH_MM_SS_description.py`
2. Implement the migration function:
   ```python
   import aiosqlite

   async def migrate_YYYY_MM_DD_HH_MM_SS_description(conn: aiosqlite.Connection) -> None:
       """Description of what this migration does."""
       await conn.execute("ALTER TABLE ...")
       await conn.commit()
   ```
3. The migration will be auto-discovered and executed in timestamp order
4. Add tests to verify the migration works correctly

## SQLite-Specific Considerations

### Dropping Columns
SQLite has limited `ALTER TABLE` support. To drop columns, use the 12-step workaround from [official documentation](https://www.sqlite.org/lang_altertable.html):

1. Create new table with desired schema
2. Copy data: `INSERT INTO new_table SELECT ... FROM old_table`
3. Drop old table: `DROP TABLE old_table`
4. Rename: `ALTER TABLE new_table RENAME TO old_table`

See `2025_01_20_14_00_00_remove_count_columns.py` for an example.

### Foreign Keys
Disable foreign keys during schema changes:
```python
await conn.execute("PRAGMA foreign_keys=OFF")
# ... make changes ...
await conn.execute("PRAGMA foreign_key_check")  # Verify integrity
await conn.execute("PRAGMA foreign_keys=ON")
```

## Testing Migrations

All migrations should have corresponding tests in `tests/integration/test_schema_migrations.py` to verify:
- Fresh database initialization works
- Existing databases migrate correctly
- Data is preserved during migrations
- Two-phase safety for distributed systems

Run migration tests:
```bash
pytest tests/integration/test_schema_migrations.py -v
```
