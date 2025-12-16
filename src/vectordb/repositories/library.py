"""Library repository for database operations."""

import json
from datetime import datetime
from typing import Any, override

from ..domain.models.library import Library
from ..domain.types import LibraryId
from .base import BaseRepository


class LibraryRepository(BaseRepository[Library]):
    """Repository for library persistence operations.

    Handles CRUD operations for Library entities with SQLite storage.
    """

    @override
    async def create(self, library: Library) -> Library:
        """Create a new library in the database.

        Args:
            library: Library entity to create

        Returns:
            Created library

        Raises:
            Exception: If creation fails
        """
        sql = """
            INSERT INTO libraries (
                library_id, name, description, vector_dimension,
                index_type, index_config, metadata,
                document_count, chunk_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            library.library_id,
            library.name,
            library.description,
            library.vector_dimension,
            library.index_type,
            json.dumps(library.index_config),
            json.dumps(library.metadata),
            library.document_count,
            library.chunk_count,
            library.created_at.isoformat(),
        )

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        return library

    @override
    async def get_by_id(self, library_id: str) -> Library | None:
        """Retrieve a library by its ID with calculated counts.

        Args:
            library_id: ID of the library

        Returns:
            Library if found, None otherwise
        """
        sql = """
            SELECT
                l.*,
                COUNT(DISTINCT d.document_id) as actual_document_count,
                COUNT(DISTINCT c.chunk_id) as actual_chunk_count
            FROM libraries l
            LEFT JOIN documents d ON l.library_id = d.library_id
            LEFT JOIN chunks c ON d.document_id = c.document_id
            WHERE l.library_id = ?
            GROUP BY l.library_id
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_library(row)

    @override
    async def update(self, library: Library) -> Library:
        """Update an existing library.

        Args:
            library: Library with updated values

        Returns:
            Updated library

        Raises:
            ValueError: If library does not exist
        """
        sql = """
            UPDATE libraries SET
                name = ?,
                description = ?,
                vector_dimension = ?,
                index_type = ?,
                index_config = ?,
                metadata = ?,
                document_count = ?,
                chunk_count = ?
            WHERE library_id = ?
        """
        params = (
            library.name,
            library.description,
            library.vector_dimension,
            library.index_type,
            json.dumps(library.index_config),
            json.dumps(library.metadata),
            library.document_count,
            library.chunk_count,
            library.library_id,
        )

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, params)
            await conn.commit()

            if cursor.rowcount == 0:
                raise ValueError(f"Library {library.library_id} not found")

        return library

    @override
    async def delete(self, library_id: str) -> bool:
        """Delete a library by its ID.

        Args:
            library_id: ID of the library to delete

        Returns:
            True if deleted, False if not found
        """
        sql = "DELETE FROM libraries WHERE library_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            await conn.commit()
            return bool(cursor.rowcount > 0)

    @override
    async def list_all(self, limit: int | None = None, offset: int = 0) -> list[Library]:
        """Retrieve all libraries with calculated counts and optional pagination.

        Args:
            limit: Maximum number of libraries to return (None for all)
            offset: Number of libraries to skip

        Returns:
            List of libraries
        """
        sql = """
            SELECT
                l.*,
                COUNT(DISTINCT d.document_id) as actual_document_count,
                COUNT(DISTINCT c.chunk_id) as actual_chunk_count
            FROM libraries l
            LEFT JOIN documents d ON l.library_id = d.library_id
            LEFT JOIN chunks c ON d.document_id = c.document_id
            GROUP BY l.library_id
            ORDER BY l.created_at DESC
        """

        if limit is not None:
            sql += f" LIMIT {limit} OFFSET {offset}"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql)
            rows = await cursor.fetchall()
            return [self._row_to_library(row) for row in rows]

    async def count_all(self) -> int:
        """Count total number of libraries.

        Returns:
            Total count of libraries
        """
        sql = "SELECT COUNT(*) as count FROM libraries"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql)
            row = await cursor.fetchone()
            return row["count"] if row else 0

    async def get_by_name(self, name: str) -> Library | None:
        """Retrieve a library by its name with calculated counts.

        Args:
            name: Name of the library

        Returns:
            Library if found, None otherwise
        """
        sql = """
            SELECT
                l.*,
                COUNT(DISTINCT d.document_id) as actual_document_count,
                COUNT(DISTINCT c.chunk_id) as actual_chunk_count
            FROM libraries l
            LEFT JOIN documents d ON l.library_id = d.library_id
            LEFT JOIN chunks c ON d.document_id = c.document_id
            WHERE l.name = ?
            GROUP BY l.library_id
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (name,))
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_library(row)

    async def increment_document_count(self, library_id: LibraryId) -> None:
        """Increment the document count for a library.

        Args:
            library_id: ID of the library
        """
        sql = """
            UPDATE libraries
            SET document_count = document_count + 1
            WHERE library_id = ?
        """

        async with self.db.connection() as conn:
            await conn.execute(sql, (library_id,))
            await conn.commit()

    async def decrement_document_count(self, library_id: LibraryId) -> None:
        """Decrement the document count for a library.

        Args:
            library_id: ID of the library
        """
        sql = """
            UPDATE libraries
            SET document_count = MAX(0, document_count - 1)
            WHERE library_id = ?
        """

        async with self.db.connection() as conn:
            await conn.execute(sql, (library_id,))
            await conn.commit()

    async def update_chunk_count(self, library_id: LibraryId, delta: int) -> None:
        """Update the chunk count for a library.

        Args:
            library_id: ID of the library
            delta: Amount to change the count by (positive or negative)
        """
        if delta == 0:
            return

        sql = """
            UPDATE libraries
            SET chunk_count = MAX(0, chunk_count + ?)
            WHERE library_id = ?
        """

        async with self.db.connection() as conn:
            await conn.execute(sql, (delta, library_id))
            await conn.commit()

    def _row_to_library(self, row: Any) -> Library:
        """Convert a database row to a Library domain model.

        Args:
            row: Database row (from query with calculated counts)

        Returns:
            Library domain model
        """
        # Use calculated counts from SQL if available, fallback to stored counts
        row_keys = row.keys()
        if "actual_document_count" in row_keys:
            document_count = row["actual_document_count"]
        else:
            document_count = row["document_count"]

        if "actual_chunk_count" in row_keys:
            chunk_count = row["actual_chunk_count"]
        else:
            chunk_count = row["chunk_count"]

        return Library(
            library_id=LibraryId(row["library_id"]),
            name=row["name"],
            description=row["description"],
            vector_dimension=row["vector_dimension"],
            index_type=row["index_type"],
            index_config=json.loads(row["index_config"]),
            metadata=json.loads(row["metadata"]),
            document_count=document_count,
            chunk_count=chunk_count,
            created_at=datetime.fromisoformat(row["created_at"]),
        )
