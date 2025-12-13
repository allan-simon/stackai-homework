"""Chunk repository for database operations."""

import json
import struct
from datetime import datetime
from typing import Any, override

from ..domain.models.chunk import Chunk
from ..domain.types import ChunkId, DocumentId, LibraryId
from .base import BaseRepository


class ChunkRepository(BaseRepository[Chunk]):
    """Repository for chunk persistence operations.

    Handles CRUD operations for Chunk entities with SQLite storage.
    Vectors are stored as packed binary data (BLOB) for efficiency.
    """

    @override
    async def create(self, chunk: Chunk) -> Chunk:
        """Create a new chunk in the database.

        Args:
            chunk: Chunk entity to create

        Returns:
            Created chunk

        Raises:
            Exception: If creation fails
        """
        sql = """
            INSERT INTO chunks (
                chunk_id, document_id, library_id, content,
                vector, metadata, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            chunk.chunk_id,
            chunk.document_id,
            chunk.library_id,
            chunk.content,
            self._pack_vector(chunk.vector),
            json.dumps(chunk.metadata),
            chunk.created_at.isoformat(),
        )

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        return chunk

    @override
    async def get_by_id(self, chunk_id: str) -> Chunk | None:
        """Retrieve a chunk by its ID.

        Args:
            chunk_id: ID of the chunk

        Returns:
            Chunk if found, None otherwise
        """
        sql = "SELECT * FROM chunks WHERE chunk_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (chunk_id,))
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_chunk(row)

    @override
    async def update(self, chunk: Chunk) -> Chunk:
        """Update an existing chunk.

        Args:
            chunk: Chunk with updated values

        Returns:
            Updated chunk

        Raises:
            ValueError: If chunk does not exist
        """
        sql = """
            UPDATE chunks SET
                content = ?,
                vector = ?,
                metadata = ?
            WHERE chunk_id = ?
        """
        params = (
            chunk.content,
            self._pack_vector(chunk.vector),
            json.dumps(chunk.metadata),
            chunk.chunk_id,
        )

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, params)
            await conn.commit()

            if cursor.rowcount == 0:
                raise ValueError(f"Chunk {chunk.chunk_id} not found")

        return chunk

    @override
    async def delete(self, chunk_id: str) -> bool:
        """Delete a chunk by its ID.

        Args:
            chunk_id: ID of the chunk to delete

        Returns:
            True if deleted, False if not found
        """
        sql = "DELETE FROM chunks WHERE chunk_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (chunk_id,))
            await conn.commit()
            return cursor.rowcount > 0

    @override
    async def list_all(self) -> list[Chunk]:
        """Retrieve all chunks.

        Returns:
            List of all chunks
        """
        sql = "SELECT * FROM chunks ORDER BY created_at DESC"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql)
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

    async def list_by_document(self, document_id: DocumentId) -> list[Chunk]:
        """Retrieve all chunks for a specific document.

        Args:
            document_id: ID of the document

        Returns:
            List of chunks in the document
        """
        sql = "SELECT * FROM chunks WHERE document_id = ? ORDER BY created_at ASC"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (document_id,))
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

    async def list_by_library(self, library_id: LibraryId) -> list[Chunk]:
        """Retrieve all chunks for a specific library.

        Args:
            library_id: ID of the library

        Returns:
            List of chunks in the library
        """
        sql = "SELECT * FROM chunks WHERE library_id = ? ORDER BY created_at DESC"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

    async def get_vectors_by_library(
        self, library_id: LibraryId
    ) -> list[tuple[ChunkId, list[float]]]:
        """Retrieve all chunk IDs and vectors for a library.

        Useful for building or rebuilding vector indexes.

        Args:
            library_id: ID of the library

        Returns:
            List of (chunk_id, vector) tuples
        """
        sql = "SELECT chunk_id, vector FROM chunks WHERE library_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            rows = await cursor.fetchall()
            return [(ChunkId(row["chunk_id"]), self._unpack_vector(row["vector"])) for row in rows]

    async def count_by_document(self, document_id: DocumentId) -> int:
        """Count chunks in a document.

        Args:
            document_id: ID of the document

        Returns:
            Number of chunks
        """
        sql = "SELECT COUNT(*) FROM chunks WHERE document_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (document_id,))
            row = await cursor.fetchone()
            return row[0] if row else 0

    async def count_by_library(self, library_id: LibraryId) -> int:
        """Count chunks in a library.

        Args:
            library_id: ID of the library

        Returns:
            Number of chunks
        """
        sql = "SELECT COUNT(*) FROM chunks WHERE library_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            row = await cursor.fetchone()
            return row[0] if row else 0

    async def delete_by_document(self, document_id: DocumentId) -> int:
        """Delete all chunks for a document.

        Args:
            document_id: ID of the document

        Returns:
            Number of chunks deleted
        """
        sql = "DELETE FROM chunks WHERE document_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (document_id,))
            await conn.commit()
            return cursor.rowcount

    def _pack_vector(self, vector: list[float]) -> bytes:
        """Pack a vector into binary format for storage.

        Uses struct.pack to convert list of floats to bytes.

        Args:
            vector: List of float values

        Returns:
            Packed binary data
        """
        return struct.pack(f"{len(vector)}f", *vector)

    def _unpack_vector(self, data: bytes) -> list[float]:
        """Unpack a vector from binary format.

        Uses struct.unpack to convert bytes back to list of floats.

        Args:
            data: Packed binary data

        Returns:
            List of float values
        """
        num_floats = len(data) // 4  # Each float is 4 bytes
        return list(struct.unpack(f"{num_floats}f", data))

    def _row_to_chunk(self, row: Any) -> Chunk:
        """Convert a database row to a Chunk domain model.

        Args:
            row: Database row

        Returns:
            Chunk domain model
        """
        return Chunk(
            chunk_id=ChunkId(row["chunk_id"]),
            document_id=DocumentId(row["document_id"]),
            library_id=LibraryId(row["library_id"]),
            content=row["content"],
            vector=self._unpack_vector(row["vector"]),
            metadata=json.loads(row["metadata"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
