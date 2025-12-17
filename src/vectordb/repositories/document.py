"""Document repository for database operations."""

import json
from datetime import datetime
from typing import Any, override

from ..domain.models.document import Document
from ..domain.types import ChunkId, DocumentId, LibraryId
from .base import BaseRepository


class DocumentRepository(BaseRepository[Document]):
    """Repository for document persistence operations.

    Handles CRUD operations for Document entities with SQLite storage.
    """

    @override
    async def create(self, document: Document) -> Document:
        """Create a new document in the database.

        Args:
            document: Document entity to create

        Returns:
            Created document

        Raises:
            Exception: If creation fails
        """
        sql = """
            INSERT INTO documents (
                document_id, library_id, title, content,
                metadata, chunk_ids, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            document.document_id,
            document.library_id,
            document.title,
            document.content,
            json.dumps(document.metadata),
            json.dumps(document.chunk_ids),
            document.created_at.isoformat(),
        )

        async with self.db.connection() as conn:
            await conn.execute(sql, params)
            await conn.commit()

        return document

    @override
    async def get_by_id(self, document_id: str) -> Document | None:
        """Retrieve a document by its ID.

        Args:
            document_id: ID of the document

        Returns:
            Document if found, None otherwise
        """
        sql = "SELECT * FROM documents WHERE document_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (document_id,))
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_document(row)

    @override
    async def update(self, document: Document) -> Document:
        """Update an existing document.

        Args:
            document: Document with updated values

        Returns:
            Updated document

        Raises:
            ValueError: If document does not exist
        """
        sql = """
            UPDATE documents SET
                title = ?,
                content = ?,
                metadata = ?,
                chunk_ids = ?
            WHERE document_id = ?
        """
        params = (
            document.title,
            document.content,
            json.dumps(document.metadata),
            json.dumps(document.chunk_ids),
            document.document_id,
        )

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, params)
            await conn.commit()

            if cursor.rowcount == 0:
                raise ValueError(f"Document {document.document_id} not found")

        return document

    @override
    async def delete(self, document_id: str) -> bool:
        """Delete a document by its ID.

        Args:
            document_id: ID of the document to delete

        Returns:
            True if deleted, False if not found
        """
        sql = "DELETE FROM documents WHERE document_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (document_id,))
            await conn.commit()
            return bool(cursor.rowcount > 0)

    @override
    async def list_all(self) -> list[Document]:
        """Retrieve all documents.

        Returns:
            List of all documents
        """
        sql = "SELECT * FROM documents ORDER BY created_at DESC"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql)
            rows = await cursor.fetchall()
            return [self._row_to_document(row) for row in rows]

    async def list_by_library(
        self, library_id: LibraryId, limit: int | None = None, offset: int = 0
    ) -> list[Document]:
        """Retrieve all documents for a specific library with optional pagination.

        Args:
            library_id: ID of the library
            limit: Maximum number of documents to return (None for all)
            offset: Number of documents to skip

        Returns:
            List of documents in the library
        """
        sql = "SELECT * FROM documents WHERE library_id = ? ORDER BY created_at DESC"

        if limit is not None:
            sql += f" LIMIT {limit} OFFSET {offset}"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            rows = await cursor.fetchall()
            return [self._row_to_document(row) for row in rows]

    async def get_by_title(self, library_id: LibraryId, title: str) -> Document | None:
        """Retrieve a document by its title within a library.

        Args:
            library_id: ID of the library
            title: Title of the document

        Returns:
            Document if found, None otherwise
        """
        sql = "SELECT * FROM documents WHERE library_id = ? AND title = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id, title))
            row = await cursor.fetchone()

            if row is None:
                return None

            return self._row_to_document(row)

    async def add_chunk_id(self, document_id: DocumentId, chunk_id: ChunkId) -> None:
        """Add a chunk ID to a document's chunk list.

        Args:
            document_id: ID of the document
            chunk_id: ID of the chunk to add
        """
        # Get current chunk_ids
        document = await self.get_by_id(document_id)
        if document is None:
            raise ValueError(f"Document {document_id} not found")

        # Add chunk_id if not already present
        if chunk_id not in document.chunk_ids:
            document.chunk_ids.append(chunk_id)
            await self.update(document)

    async def remove_chunk_id(self, document_id: DocumentId, chunk_id: ChunkId) -> None:
        """Remove a chunk ID from a document's chunk list.

        Args:
            document_id: ID of the document
            chunk_id: ID of the chunk to remove
        """
        # Get current chunk_ids
        document = await self.get_by_id(document_id)
        if document is None:
            raise ValueError(f"Document {document_id} not found")

        # Remove chunk_id if present
        if chunk_id in document.chunk_ids:
            document.chunk_ids.remove(chunk_id)
            await self.update(document)

    async def clear_chunk_ids(self, document_id: DocumentId) -> None:
        """Clear all chunk IDs from a document's chunk list.

        Args:
            document_id: ID of the document
        """
        # Get current document
        document = await self.get_by_id(document_id)
        if document is None:
            raise ValueError(f"Document {document_id} not found")

        # Clear chunk_ids list
        document.chunk_ids = []
        await self.update(document)

    async def count_by_library(self, library_id: LibraryId) -> int:
        """Count documents in a library.

        Args:
            library_id: ID of the library

        Returns:
            Number of documents
        """
        sql = "SELECT COUNT(*) FROM documents WHERE library_id = ?"

        async with self.db.connection() as conn:
            cursor = await conn.execute(sql, (library_id,))
            row = await cursor.fetchone()
            return row[0] if row else 0

    def _row_to_document(self, row: Any) -> Document:
        """Convert a database row to a Document domain model.

        Args:
            row: Database row

        Returns:
            Document domain model
        """
        return Document(
            document_id=DocumentId(row["document_id"]),
            library_id=LibraryId(row["library_id"]),
            title=row["title"],
            content=row["content"],
            metadata=json.loads(row["metadata"]),
            chunk_ids=[ChunkId(cid) for cid in json.loads(row["chunk_ids"])],
            created_at=datetime.fromisoformat(row["created_at"]),
        )
