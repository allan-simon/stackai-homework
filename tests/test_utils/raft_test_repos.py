"""In-memory repositories for testing Raft state machine.

These repositories test BEHAVIOR, not implementation details. They track
actual state changes instead of mocking method calls.
"""

from typing import Optional

from vectordb.domain.models.chunk import Chunk
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.types import DocumentId


class InMemoryChunkRepository:
    """In-memory chunk repository for testing."""

    def __init__(self):
        self.chunks: dict[str, Chunk] = {}

    async def create(self, chunk: Chunk) -> Chunk:
        """Create a chunk."""
        self.chunks[chunk.chunk_id] = chunk
        return chunk

    async def get_by_id(self, chunk_id: str) -> Optional[Chunk]:
        """Get chunk by ID."""
        return self.chunks.get(chunk_id)

    async def update(self, chunk: Chunk) -> Chunk:
        """Update a chunk."""
        self.chunks[chunk.chunk_id] = chunk
        return chunk

    async def delete(self, chunk_id: str) -> None:
        """Delete a chunk."""
        self.chunks.pop(chunk_id, None)


class InMemoryDocumentRepository:
    """In-memory document repository for testing."""

    def __init__(self):
        self.documents: dict[str, Document] = {}

    async def create(self, document: Document) -> Document:
        """Create a document."""
        self.documents[document.document_id] = document
        return document

    async def get_by_id(self, document_id: str) -> Optional[Document]:
        """Get document by ID."""
        return self.documents.get(document_id)

    async def add_chunk_id(self, document_id: DocumentId, chunk_id: str) -> None:
        """Add a chunk ID to a document's chunk list."""
        doc = self.documents.get(str(document_id))
        if doc and chunk_id not in doc.chunk_ids:
            doc.chunk_ids.append(chunk_id)

    async def update(self, document: Document) -> Document:
        """Update a document."""
        self.documents[document.document_id] = document
        return document

    async def delete(self, document_id: str) -> None:
        """Delete a document."""
        self.documents.pop(document_id, None)


class InMemoryLibraryRepository:
    """In-memory library repository for testing."""

    def __init__(self):
        self.libraries: dict[str, Library] = {}

    async def create(self, library: Library) -> Library:
        """Create a library."""
        self.libraries[library.library_id] = library
        return library

    async def get_by_id(self, library_id: str) -> Optional[Library]:
        """Get library by ID."""
        return self.libraries.get(library_id)

    async def update(self, library: Library) -> Library:
        """Update a library."""
        self.libraries[library.library_id] = library
        return library

    async def delete(self, library_id: str) -> None:
        """Delete a library."""
        self.libraries.pop(library_id, None)
