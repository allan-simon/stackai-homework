"""Idempotency key repository for database operations."""

from datetime import UTC, datetime, timedelta
from typing import Any, override

from ..domain.models.idempotency_key import IdempotencyKey
from .base import BaseRepository


class IdempotencyRepository(BaseRepository[IdempotencyKey]):
    """Repository for idempotency key persistence operations.

    Handles CRUD operations for IdempotencyKey entities with SQLite storage.
    Idempotency keys prevent duplicate operations on retry.
    """

    @override
    async def create(self, key: IdempotencyKey) -> IdempotencyKey:
        """Store a new idempotency key.

        Args:
            key: IdempotencyKey to store

        Returns:
            Created idempotency key

        Raises:
            Exception: If key already exists (duplicate)
        """
        sql = """
            INSERT INTO idempotency_keys (
                idempotency_key, operation_type, resource_id, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?)
        """
        params = (
            key.idempotency_key,
            key.operation_type,
            key.resource_id,
            key.created_at.isoformat(),
            key.expires_at.isoformat(),
        )

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        return key

    @override
    async def get_by_id(self, idempotency_key: str) -> IdempotencyKey | None:
        """Retrieve an idempotency key by its key string.

        Args:
            idempotency_key: The idempotency key string

        Returns:
            IdempotencyKey if found and not expired, None otherwise
        """
        sql = "SELECT * FROM idempotency_keys WHERE idempotency_key = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (idempotency_key,))
            row = await cursor.fetchone()

            if row is None:
                return None

            key = self._row_to_key(row)

            # Don't return expired keys
            if key.is_expired():
                return None

            return key

    async def get_by_resource(self, operation_type: str, resource_id: str) -> IdempotencyKey | None:
        """Find an idempotency key by operation type and resource ID.

        Useful for checking if a resource was created by a specific operation.

        Args:
            operation_type: Type of operation ("create_document", etc.)
            resource_id: ID of the resource (document_id, chunk_id, etc.)

        Returns:
            IdempotencyKey if found and not expired, None otherwise
        """
        sql = """
            SELECT * FROM idempotency_keys
            WHERE operation_type = ? AND resource_id = ?
            ORDER BY created_at DESC
            LIMIT 1
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (operation_type, resource_id))
            row = await cursor.fetchone()

            if row is None:
                return None

            key = self._row_to_key(row)

            # Don't return expired keys
            if key.is_expired():
                return None

            return key

    @override
    async def update(self, key: IdempotencyKey) -> IdempotencyKey:
        """Update an idempotency key (not typically used).

        Args:
            key: IdempotencyKey with updated values

        Returns:
            Updated key
        """
        # Idempotency keys are immutable after creation
        # This method is here to satisfy BaseRepository but shouldn't be used
        raise NotImplementedError("Idempotency keys cannot be updated")

    @override
    async def delete(self, idempotency_key: str) -> bool:
        """Delete an idempotency key by its key string.

        Args:
            idempotency_key: The idempotency key to delete

        Returns:
            True if deleted, False if not found
        """
        sql = "DELETE FROM idempotency_keys WHERE idempotency_key = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (idempotency_key,))
            await conn.commit()
            return bool(cursor.rowcount > 0)

    @override
    async def list_all(self) -> list[IdempotencyKey]:
        """Retrieve all idempotency keys (excluding expired).

        Returns:
            List of all non-expired idempotency keys
        """
        sql = "SELECT * FROM idempotency_keys ORDER BY created_at DESC"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql)
            rows = await cursor.fetchall()
            return [key for row in rows if not (key := self._row_to_key(row)).is_expired()]

    async def cleanup_expired(self, batch_size: int = 1000) -> int:
        """Delete expired idempotency keys.

        This should be called periodically (e.g., hourly) to keep the table size manageable.

        Args:
            batch_size: Maximum number of keys to delete in one batch

        Returns:
            Number of keys deleted
        """
        now = datetime.now(UTC).isoformat()
        # SQLite DELETE with LIMIT requires compile-time option, use subquery instead
        sql = """
            DELETE FROM idempotency_keys
            WHERE idempotency_key IN (
                SELECT idempotency_key FROM idempotency_keys
                WHERE expires_at < ?
                LIMIT ?
            )
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (now, batch_size))
            await conn.commit()
            return int(cursor.rowcount)

    async def store(
        self,
        key: str,
        operation: str,
        resource_id: str,
        ttl_hours: int = 24,
    ) -> IdempotencyKey:
        """Convenience method to store a new idempotency key.

        Args:
            key: The idempotency key string
            operation: Type of operation ("create_document", etc.)
            resource_id: ID of the created resource
            ttl_hours: Time-to-live in hours (default: 24)

        Returns:
            Created IdempotencyKey

        Raises:
            Exception: If key already exists
        """
        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=ttl_hours)

        idem_key = IdempotencyKey(
            idempotency_key=key,
            operation_type=operation,
            resource_id=resource_id,
            created_at=now,
            expires_at=expires_at,
        )

        return await self.create(idem_key)

    def _row_to_key(self, row: Any) -> IdempotencyKey:
        """Convert a database row to an IdempotencyKey domain model.

        Args:
            row: Database row

        Returns:
            IdempotencyKey domain model
        """
        return IdempotencyKey(
            idempotency_key=row["idempotency_key"],
            operation_type=row["operation_type"],
            resource_id=row["resource_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
        )
