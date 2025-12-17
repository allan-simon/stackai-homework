"""Integration tests for idempotency key functionality.

Tests verify that duplicate operations with the same idempotency key
return the same resource without creating duplicates.
"""

from datetime import UTC, datetime, timedelta

import pytest

from vectordb.domain.models.idempotency_key import IdempotencyKey
from vectordb.repositories.idempotency import IdempotencyRepository
from vectordb.storage.database import Database


class TestIdempotencyRepository:
    """Test idempotency key storage and retrieval."""

    async def test_store_and_retrieve_key(self, tmp_path):
        """Store a key and retrieve it successfully."""
        db = Database(tmp_path / "test.db")
        await db.initialize()
        repo = IdempotencyRepository(db)

        # Store key
        key = await repo.store(
            key="test_key_123",
            operation="create_document",
            resource_id="doc-123",
            ttl_hours=24,
        )

        assert key.idempotency_key == "test_key_123"
        assert key.operation_type == "create_document"
        assert key.resource_id == "doc-123"

        # Retrieve key
        retrieved = await repo.get_by_id("test_key_123")
        assert retrieved is not None
        assert retrieved.idempotency_key == "test_key_123"
        assert retrieved.resource_id == "doc-123"

    async def test_nonexistent_key_returns_none(self, tmp_path):
        """Retrieving nonexistent key returns None."""
        db = Database(tmp_path / "test.db")
        await db.initialize()
        repo = IdempotencyRepository(db)

        result = await repo.get_by_id("nonexistent_key")
        assert result is None

    async def test_expired_keys_not_returned(self, tmp_path):
        """Expired keys are not returned by get_by_id."""
        db = Database(tmp_path / "test.db")
        await db.initialize()
        repo = IdempotencyRepository(db)

        # Create expired key (TTL in the past)
        now = datetime.now(UTC)
        expired_key = IdempotencyKey(
            idempotency_key="expired_key",
            operation_type="create_document",
            resource_id="doc-1",
            created_at=now - timedelta(hours=25),
            expires_at=now - timedelta(hours=1),  # Expired 1 hour ago
        )
        await repo.create(expired_key)

        # Should not be returned
        result = await repo.get_by_id("expired_key")
        assert result is None

    async def test_cleanup_removes_expired_keys(self, tmp_path):
        """Cleanup removes expired keys but keeps valid ones."""
        db = Database(tmp_path / "test.db")
        await db.initialize()
        repo = IdempotencyRepository(db)

        now = datetime.now(UTC)

        # Create expired key
        expired_key = IdempotencyKey(
            idempotency_key="expired_key",
            operation_type="create_document",
            resource_id="doc-1",
            created_at=now - timedelta(hours=25),
            expires_at=now - timedelta(hours=1),
        )
        await repo.create(expired_key)

        # Create valid key
        valid_key = IdempotencyKey(
            idempotency_key="valid_key",
            operation_type="create_document",
            resource_id="doc-2",
            created_at=now,
            expires_at=now + timedelta(hours=23),
        )
        await repo.create(valid_key)

        # Run cleanup
        deleted_count = await repo.cleanup_expired()
        assert deleted_count == 1

        # Verify expired key removed, valid key remains
        assert await repo.get_by_id("expired_key") is None
        assert await repo.get_by_id("valid_key") is not None

    async def test_get_by_resource_finds_key(self, tmp_path):
        """Find key by operation type and resource ID."""
        db = Database(tmp_path / "test.db")
        await db.initialize()
        repo = IdempotencyRepository(db)

        await repo.store(
            key="key_for_doc_123",
            operation="create_document",
            resource_id="doc-123",
        )

        # Find by resource
        found = await repo.get_by_resource("create_document", "doc-123")
        assert found is not None
        assert found.idempotency_key == "key_for_doc_123"
        assert found.resource_id == "doc-123"

    async def test_duplicate_key_raises_error(self, tmp_path):
        """Storing same key twice raises error."""
        db = Database(tmp_path / "test.db")
        await db.initialize()
        repo = IdempotencyRepository(db)

        await repo.store(key="duplicate_key", operation="create_document", resource_id="doc-1")

        # Attempt to store same key again
        with pytest.raises(Exception):  # SQLite IntegrityError
            await repo.store(key="duplicate_key", operation="create_document", resource_id="doc-2")


class TestIdempotencyBehavior:
    """Test idempotency behavior through the full stack."""

    async def test_duplicate_operation_returns_existing_resource(self, tmp_path):
        """Repeating operation with same key returns existing resource."""
        from vectordb.clustering.raft_state_machine import RaftStateMachine
        from vectordb.domain.models.library import Library
        from vectordb.repositories.chunk import ChunkRepository
        from vectordb.repositories.document import DocumentRepository
        from vectordb.repositories.library import LibraryRepository

        db = Database(tmp_path / "test.db")
        await db.initialize()

        doc_repo = DocumentRepository(db)
        chunk_repo = ChunkRepository(db)
        library_repo = LibraryRepository(db)
        idempotency_repo = IdempotencyRepository(db)

        # Create test library first (required for foreign key)
        test_library = Library(
            library_id="lib-1",
            name="Test Library",
            description="Test",
            vector_dimension=128,
            index_type="flat",
            index_config={},
            metadata={},
            created_at=datetime.now(UTC),
        )
        await library_repo.create(test_library)

        state_machine = RaftStateMachine(
            chunk_repo=chunk_repo,
            document_repo=doc_repo,
            library_repo=library_repo,
            idempotency_repo=idempotency_repo,
            index_manager=None,
        )

        # Create document with idempotency key
        command1 = {
            "document_id": "doc-123",
            "library_id": "lib-1",
            "title": "Test Doc",
            "content": "Test content",
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "idem_key_123",
        }
        await state_machine._apply_create_document(command1)

        # Verify document created
        doc = await doc_repo.get_by_id("doc-123")
        assert doc is not None
        assert doc.title == "Test Doc"

        # Repeat operation with same idempotency key (simulate retry)
        command2 = {
            "document_id": "doc-456",  # Different ID!
            "library_id": "lib-1",
            "title": "Different Title",
            "content": "Different content",
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "idem_key_123",  # Same key
        }
        await state_machine._apply_create_document(command2)

        # Should NOT create second document
        doc2 = await doc_repo.get_by_id("doc-456")
        assert doc2 is None  # Not created

        # Original document still exists unchanged
        original = await doc_repo.get_by_id("doc-123")
        assert original is not None
        assert original.title == "Test Doc"

    async def test_different_keys_create_separate_resources(self, tmp_path):
        """Different idempotency keys create separate resources."""
        from vectordb.clustering.raft_state_machine import RaftStateMachine
        from vectordb.domain.models.library import Library
        from vectordb.repositories.chunk import ChunkRepository
        from vectordb.repositories.document import DocumentRepository
        from vectordb.repositories.library import LibraryRepository

        db = Database(tmp_path / "test.db")
        await db.initialize()

        library_repo = LibraryRepository(db)

        # Create test library
        test_library = Library(
            library_id="lib-1",
            name="Test Library",
            description="Test",
            vector_dimension=128,
            index_type="flat",
            index_config={},
            metadata={},
            created_at=datetime.now(UTC),
        )
        await library_repo.create(test_library)

        state_machine = RaftStateMachine(
            chunk_repo=ChunkRepository(db),
            document_repo=DocumentRepository(db),
            library_repo=library_repo,
            idempotency_repo=IdempotencyRepository(db),
            index_manager=None,
        )

        # Create first document
        command1 = {
            "document_id": "doc-1",
            "library_id": "lib-1",
            "title": "Doc 1",
            "content": "Content 1",
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "key_1",
        }
        await state_machine._apply_create_document(command1)

        # Create second document with different key
        command2 = {
            "document_id": "doc-2",
            "library_id": "lib-1",
            "title": "Doc 2",
            "content": "Content 2",
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "key_2",  # Different key
        }
        await state_machine._apply_create_document(command2)

        # Both documents should exist
        doc_repo = DocumentRepository(db)
        doc1 = await doc_repo.get_by_id("doc-1")
        doc2 = await doc_repo.get_by_id("doc-2")
        assert doc1 is not None
        assert doc2 is not None
        assert doc1.title == "Doc 1"
        assert doc2.title == "Doc 2"

    async def test_no_idempotency_key_creates_resource(self, tmp_path):
        """Operation without idempotency key still works."""
        from vectordb.clustering.raft_state_machine import RaftStateMachine
        from vectordb.domain.models.library import Library
        from vectordb.repositories.chunk import ChunkRepository
        from vectordb.repositories.document import DocumentRepository
        from vectordb.repositories.library import LibraryRepository

        db = Database(tmp_path / "test.db")
        await db.initialize()

        library_repo = LibraryRepository(db)

        # Create test library
        test_library = Library(
            library_id="lib-1",
            name="Test Library",
            description="Test",
            vector_dimension=128,
            index_type="flat",
            index_config={},
            metadata={},
            created_at=datetime.now(UTC),
        )
        await library_repo.create(test_library)

        state_machine = RaftStateMachine(
            chunk_repo=ChunkRepository(db),
            document_repo=DocumentRepository(db),
            library_repo=library_repo,
            idempotency_repo=IdempotencyRepository(db),
            index_manager=None,
        )

        # Create document without idempotency key
        command = {
            "document_id": "doc-1",
            "library_id": "lib-1",
            "title": "No Key Doc",
            "content": "Content",
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            # No idempotency_key field
        }
        await state_machine._apply_create_document(command)

        # Document should be created
        doc_repo = DocumentRepository(db)
        doc = await doc_repo.get_by_id("doc-1")
        assert doc is not None
        assert doc.title == "No Key Doc"

    async def test_idempotency_works_for_chunks(self, tmp_path):
        """Idempotency works for chunk creation."""
        from vectordb.clustering.raft_state_machine import RaftStateMachine
        from vectordb.domain.models.document import Document
        from vectordb.domain.models.library import Library
        from vectordb.domain.types import LibraryId
        from vectordb.repositories.chunk import ChunkRepository
        from vectordb.repositories.document import DocumentRepository
        from vectordb.repositories.library import LibraryRepository

        db = Database(tmp_path / "test.db")
        await db.initialize()

        doc_repo = DocumentRepository(db)
        chunk_repo = ChunkRepository(db)
        library_repo = LibraryRepository(db)

        # Create test library first
        test_library = Library(
            library_id="lib-1",
            name="Test Library",
            description="Test",
            vector_dimension=128,
            index_type="flat",
            index_config={},
            metadata={},
            created_at=datetime.now(UTC),
        )
        await library_repo.create(test_library)

        # Create test document
        test_doc = Document(
            document_id="doc-1",
            library_id=LibraryId("lib-1"),
            title="Test",
            content="Test content",
            metadata={},
            chunk_ids=[],
            created_at=datetime.now(UTC),
        )
        await doc_repo.create(test_doc)

        state_machine = RaftStateMachine(
            chunk_repo=chunk_repo,
            document_repo=doc_repo,
            library_repo=LibraryRepository(db),
            idempotency_repo=IdempotencyRepository(db),
            index_manager=None,
        )

        # Create chunk with idempotency key
        command1 = {
            "chunk_id": "chunk-1",
            "document_id": "doc-1",
            "library_id": "lib-1",
            "start_offset": 0,
            "end_offset": 10,
            "content": "test",
            "vector": [0.1] * 128,
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "chunk_key_1",
        }
        await state_machine._apply_create_chunk(command1)

        # Verify chunk created
        chunk = await chunk_repo.get_by_id("chunk-1")
        assert chunk is not None

        # Retry with same key (different chunk ID)
        command2 = {
            "chunk_id": "chunk-2",  # Different ID
            "document_id": "doc-1",
            "library_id": "lib-1",
            "start_offset": 0,
            "end_offset": 10,
            "content": "test",
            "vector": [0.1] * 128,
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "chunk_key_1",  # Same key
        }
        await state_machine._apply_create_chunk(command2)

        # Second chunk should not be created
        chunk2 = await chunk_repo.get_by_id("chunk-2")
        assert chunk2 is None

    async def test_idempotency_works_for_libraries(self, tmp_path):
        """Idempotency works for library creation."""
        from vectordb.clustering.raft_state_machine import RaftStateMachine
        from vectordb.repositories.chunk import ChunkRepository
        from vectordb.repositories.document import DocumentRepository
        from vectordb.repositories.library import LibraryRepository

        db = Database(tmp_path / "test.db")
        await db.initialize()

        library_repo = LibraryRepository(db)

        state_machine = RaftStateMachine(
            chunk_repo=ChunkRepository(db),
            document_repo=DocumentRepository(db),
            library_repo=library_repo,
            idempotency_repo=IdempotencyRepository(db),
            index_manager=None,
        )

        # Create library with idempotency key
        command1 = {
            "library_id": "lib-1",
            "name": "Test Library",
            "description": "Test",
            "vector_dimension": 128,
            "index_type": "flat",
            "index_config": {},
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "lib_key_1",
        }
        await state_machine._apply_create_library(command1)

        # Verify library created
        lib = await library_repo.get_by_id("lib-1")
        assert lib is not None
        assert lib.name == "Test Library"

        # Retry with same key (different library ID)
        command2 = {
            "library_id": "lib-2",  # Different ID
            "name": "Different Library",
            "description": "Different",
            "vector_dimension": 256,
            "index_type": "ivf",
            "index_config": {},
            "metadata": {},
            "created_at": datetime.now(UTC).isoformat(),
            "idempotency_key": "lib_key_1",  # Same key
        }
        await state_machine._apply_create_library(command2)

        # Second library should not be created
        lib2 = await library_repo.get_by_id("lib-2")
        assert lib2 is None

        # Original unchanged
        original = await library_repo.get_by_id("lib-1")
        assert original.name == "Test Library"
        assert original.vector_dimension == 128
