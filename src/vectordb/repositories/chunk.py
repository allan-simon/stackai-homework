"""Chunk repository for database operations."""

import json
import struct
from datetime import datetime
from typing import Any, override

from ..domain.models.chunk import Chunk
from ..domain.types import ChunkId, DocumentId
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
                chunk_id, document_id, start_offset, end_offset,
                content, vector, metadata, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            chunk.chunk_id,
            chunk.document_id,
            chunk.start_offset,
            chunk.end_offset,
            chunk.content if chunk.content else None,  # Optional
            self._pack_vector(chunk.vector),
            json.dumps(chunk.metadata),
            chunk.created_at.isoformat(),
        )

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        return chunk

    async def create_many(self, chunks: list[Chunk]) -> list[Chunk]:
        """Create multiple chunks in a single transaction.

        Uses SQLite's executemany() for efficient batch insertion.

        Args:
            chunks: List of chunk entities to create

        Returns:
            List of created chunks

        Raises:
            Exception: If creation fails (all-or-nothing)
        """
        if not chunks:
            return []

        sql = """
            INSERT INTO chunks (
                chunk_id, document_id, start_offset, end_offset,
                content, vector, metadata, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """

        # Prepare all parameters for executemany
        params_list = [
            (
                chunk.chunk_id,
                chunk.document_id,
                chunk.start_offset,
                chunk.end_offset,
                chunk.content if chunk.content else None,
                self._pack_vector(chunk.vector),
                json.dumps(chunk.metadata),
                chunk.created_at.isoformat(),
            )
            for chunk in chunks
        ]

        async with self.db.connection() as conn:
            await conn.executemany(sql, params_list)
            await conn.commit()

        return chunks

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

    async def get_by_id_with_content(self, chunk_id: str) -> Chunk | None:
        """Retrieve a chunk with content extracted via SQL SUBSTR.

        Uses a JOIN with SQL's SUBSTR function to extract chunk content
        directly in the query, avoiding separate document fetches and
        Python string slicing.

        Args:
            chunk_id: ID of the chunk

        Returns:
            Chunk with extracted content, or None if not found
        """
        sql = """
            SELECT
                chunks.chunk_id, chunks.document_id, chunks.start_offset,
                chunks.end_offset,
                SUBSTR(documents.content, chunks.start_offset + 1, chunks.end_offset - chunks.start_offset) as content,
                chunks.vector, chunks.metadata, chunks.created_at
            FROM chunks
            JOIN documents ON chunks.document_id = documents.document_id
            WHERE chunks.chunk_id = ?
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (chunk_id,))
            row = await cursor.fetchone()

            if row is None:
                return None

            # Row now has extracted_content in position 4 (where content normally is)
            return self._row_to_chunk(row)

    async def get_by_ids(self, chunk_ids: list[str]) -> list[Chunk]:
        """Retrieve multiple chunks by their IDs.

        Args:
            chunk_ids: List of chunk IDs to retrieve

        Returns:
            List of chunks found (may be fewer than requested if some don't exist)
        """
        if not chunk_ids:
            return []

        # Build SQL with parameterized placeholders for each ID
        placeholders = ",".join("?" * len(chunk_ids))
        sql = f"SELECT * FROM chunks WHERE chunk_id IN ({placeholders})"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, chunk_ids)
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

    async def get_by_ids_with_content(self, chunk_ids: list[str]) -> list[Chunk]:
        """Retrieve multiple chunks with content extracted via SQL SUBSTR.

        Uses a JOIN with SQL's SUBSTR function to extract chunk content
        directly in the query, avoiding separate document fetches.

        Args:
            chunk_ids: List of chunk IDs to retrieve

        Returns:
            List of chunks with extracted content (may be fewer than requested if some don't exist)
        """
        if not chunk_ids:
            return []

        # Build SQL with parameterized placeholders for each ID
        placeholders = ",".join("?" * len(chunk_ids))
        sql = f"""
            SELECT
                chunks.chunk_id, chunks.document_id, chunks.start_offset,
                chunks.end_offset,
                SUBSTR(documents.content, chunks.start_offset + 1, chunks.end_offset - chunks.start_offset) as content,
                chunks.vector, chunks.metadata, chunks.created_at
            FROM chunks
            JOIN documents ON chunks.document_id = documents.document_id
            WHERE chunks.chunk_id IN ({placeholders})
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, chunk_ids)
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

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
            return bool(cursor.rowcount > 0)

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

    async def list_by_document(
        self, document_id: DocumentId, limit: int | None = None, offset: int = 0
    ) -> list[Chunk]:
        """Retrieve all chunks for a specific document with optional pagination.

        Args:
            document_id: ID of the document
            limit: Maximum number of chunks to return (None for all)
            offset: Number of chunks to skip

        Returns:
            List of chunks in the document
        """
        sql = "SELECT * FROM chunks WHERE document_id = ? ORDER BY created_at ASC"

        if limit is not None:
            sql += f" LIMIT {limit} OFFSET {offset}"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (document_id,))
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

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
            return int(cursor.rowcount)

    async def list_by_library(self, library_id: str) -> list[Chunk]:
        """Retrieve all chunks for a specific library.

        This method joins through the documents table since chunks
        don't have a direct library_id reference.

        Args:
            library_id: ID of the library

        Returns:
            List of all chunks in the library

        Example:
            >>> chunks = await chunk_repo.list_by_library("lib-123")
            >>> print(f"Found {len(chunks)} chunks in library")
        """
        sql = """
            SELECT c.* FROM chunks c
            INNER JOIN documents d ON c.document_id = d.document_id
            WHERE d.library_id = ?
            ORDER BY c.created_at ASC
        """

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            rows = await cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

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
            start_offset=row["start_offset"],
            end_offset=row["end_offset"],
            vector=self._unpack_vector(row["vector"]),
            metadata=json.loads(row["metadata"]),
            content=row["content"] if row["content"] else "",  # Optional field
            created_at=datetime.fromisoformat(row["created_at"]),
        )
