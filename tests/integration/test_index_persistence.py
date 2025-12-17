"""Integration tests for index persistence and recovery.

These tests verify that vector indexes can be recovered from SQLite
after a simulated restart, ensuring data persistence across restarts.
"""

from pathlib import Path

import pytest

from vectordb.domain.models.chunk import Chunk
from vectordb.domain.models.document import Document
from vectordb.domain.models.library import Library
from vectordb.domain.schemas.search import SearchRequest
from vectordb.repositories.chunk import ChunkRepository
from vectordb.repositories.document import DocumentRepository
from vectordb.repositories.library import LibraryRepository
from vectordb.services.chunk_service import ChunkService
from vectordb.services.index_manager import IndexManager
from vectordb.services.index_recovery import IndexRecoveryService
from vectordb.services.search_service import SearchService
from vectordb.storage.database import Database


@pytest.fixture
async def db(tmp_path: Path):
    """Create a temporary test database."""
    db_path = tmp_path / "test_persistence.db"
    database = Database(db_path)
    await database.initialize()
    yield database
    await database.close()


@pytest.fixture
def library_repo(db):
    """Create a library repository."""
    return LibraryRepository(db)


@pytest.fixture
def document_repo(db):
    """Create a document repository."""
    return DocumentRepository(db)


@pytest.fixture
def chunk_repo(db):
    """Create a chunk repository."""
    return ChunkRepository(db)


@pytest.fixture
def index_manager(library_repo):
    """Create an index manager."""
    manager = IndexManager(library_repo)
    # Mark as ready initially (simulates post-recovery state)
    manager.mark_ready()
    return manager


@pytest.fixture
def chunk_service(chunk_repo, document_repo, library_repo, index_manager):
    """Create a chunk service."""
    return ChunkService(chunk_repo, document_repo, library_repo, index_manager)


@pytest.fixture
def search_service(library_repo, chunk_repo, document_repo, index_manager):
    """Create a search service."""
    return SearchService(library_repo, chunk_repo, document_repo, index_manager)


@pytest.fixture
async def populated_library(library_repo, chunk_repo):
    """Create a library with test data.

    Returns:
        Tuple of (library, chunks, document)
    """
    # Create library
    library = Library.create(
        name="persistence_test",
        description="Test library for persistence",
        vector_dimension=3,
        index_type="flat",
    )
    library = await library_repo.create(library)

    # Create document with concatenated chunk content
    document_content = "chunk 1chunk 2chunk 3chunk 4"
    document = Document.create(
        library_id=library.library_id,
        title="Test Document",
        content=document_content,
    )
    document = await DocumentRepository(library_repo.db).create(document)

    # Create chunks with known vectors using offsets
    # Offsets: chunk 1=0-7, chunk 2=7-14, chunk 3=14-21, chunk 4=21-28
    test_vectors = [
        ([1.0, 0.0, 0.0], 0, 7),  # "chunk 1"
        ([0.0, 1.0, 0.0], 7, 14),  # "chunk 2"
        ([0.0, 0.0, 1.0], 14, 21),  # "chunk 3"
        ([0.5, 0.5, 0.0], 21, 28),  # "chunk 4"
    ]

    chunks = []
    for vector, start, end in test_vectors:
        chunk = Chunk.create(
            document_id=document.document_id,
            start_offset=start,
            end_offset=end,
            vector=vector,
            metadata={"test": True},
        )
        created_chunk = await chunk_repo.create(chunk)
        chunks.append(created_chunk)

    return library, chunks, document


@pytest.mark.asyncio
async def test_recovery_service_recovers_all_libraries(
    db, library_repo, chunk_repo, populated_library
):
    """Test that recovery service can recover indexes from SQLite."""
    library, chunks, _ = populated_library

    # Create a fresh index manager (simulates restart)
    index_manager = IndexManager(library_repo)
    assert index_manager.is_warming_up() is True

    # Run recovery
    recovery_service = IndexRecoveryService(library_repo, chunk_repo, index_manager)
    stats = await recovery_service.recover_all_indexes()

    # Verify recovery statistics
    assert stats["total_libraries"] == 1
    assert stats["total_vectors"] == 4
    # Note: duration_seconds not checked (informational only, can be 0 for tiny datasets)

    # Verify the index was populated
    index = await index_manager.get_index(library.library_id)
    assert await index.size() == 4
    assert index.dimension() == 3


@pytest.mark.asyncio
async def test_search_works_after_recovery(
    db, library_repo, chunk_repo, document_repo, populated_library
):
    """Test that search works after index recovery from SQLite."""
    library, chunks, _ = populated_library

    # Simulate restart: Create fresh index manager and run recovery
    index_manager = IndexManager(library_repo)
    recovery_service = IndexRecoveryService(library_repo, chunk_repo, index_manager)
    await recovery_service.recover_all_indexes()
    index_manager.mark_ready()

    # Create search service with recovered index
    search_service = SearchService(library_repo, chunk_repo, document_repo, index_manager)

    # Search for vector close to [1, 0, 0] (should find chunk 1)
    search_request = SearchRequest(
        query_vector=[0.9, 0.1, 0.0],
        k=2,
    )

    results = await search_service.search(library.library_id, search_request)

    # Verify search results
    assert len(results.results) == 2
    assert results.results[0].content == "chunk 1"  # Closest match
    assert results.results[0].score > 0.8  # High similarity


@pytest.mark.asyncio
async def test_recovery_handles_empty_database(db, library_repo, chunk_repo):
    """Test that recovery works on empty database."""
    index_manager = IndexManager(library_repo)
    recovery_service = IndexRecoveryService(library_repo, chunk_repo, index_manager)

    stats = await recovery_service.recover_all_indexes()

    assert stats["total_libraries"] == 0
    assert stats["total_vectors"] == 0
    assert recovery_service.is_ready() is True


@pytest.mark.asyncio
async def test_recovery_handles_multiple_libraries(db, library_repo, chunk_repo):
    """Test recovery with multiple libraries."""
    # Create two libraries with chunks
    libraries_data = []

    for i in range(2):
        library = Library.create(
            name=f"lib_{i}",
            description=f"Library {i}",
            vector_dimension=3,
            index_type="flat",
        )
        library = await library_repo.create(library)

        # Create document with concatenated chunk content
        chunk_contents = [f"chunk {i}-{j}" for j in range(3)]
        document_content = "".join(chunk_contents)
        document = Document.create(
            library_id=library.library_id,
            title=f"Doc {i}",
            content=document_content,
        )
        document = await DocumentRepository(library_repo.db).create(document)

        # Create chunks with offsets
        current_offset = 0
        for j in range(3):
            chunk_text = chunk_contents[j]
            start = current_offset
            end = current_offset + len(chunk_text)
            chunk = Chunk.create(
                document_id=document.document_id,
                start_offset=start,
                end_offset=end,
                vector=[float(j), 0.0, 0.0],
                metadata={},
            )
            await chunk_repo.create(chunk)
            current_offset = end

        libraries_data.append((library, document))

    # Run recovery
    index_manager = IndexManager(library_repo)
    recovery_service = IndexRecoveryService(library_repo, chunk_repo, index_manager)
    stats = await recovery_service.recover_all_indexes()

    # Verify all libraries were recovered
    assert stats["total_libraries"] == 2
    assert stats["total_vectors"] == 6

    # Verify each index
    for library, _ in libraries_data:
        index = await index_manager.get_index(library.library_id)
        assert await index.size() == 3


@pytest.mark.asyncio
async def test_index_manager_warm_up_state(library_repo):
    """Test IndexManager warm-up state tracking."""
    index_manager = IndexManager(library_repo)

    # Should start in warm-up state
    assert index_manager.is_warming_up() is True

    # Mark as ready
    index_manager.mark_ready()
    assert index_manager.is_warming_up() is False


@pytest.mark.asyncio
async def test_recovery_progress_tracking(db, library_repo, chunk_repo, populated_library):
    """Test that recovery tracks progress correctly."""
    library, chunks, _ = populated_library

    index_manager = IndexManager(library_repo)
    recovery_service = IndexRecoveryService(library_repo, chunk_repo, index_manager)

    # Check initial progress
    progress = recovery_service.get_recovery_progress()
    assert progress["is_recovering"] is False
    assert progress["recovery_complete"] is False

    # Run recovery
    await recovery_service.recover_all_indexes()

    # Check final progress
    progress = recovery_service.get_recovery_progress()
    assert progress["is_recovering"] is False
    assert progress["recovery_complete"] is True
    assert progress["total_libraries"] == 1
    assert progress["libraries_complete"] == 1


@pytest.mark.asyncio
async def test_search_returns_correct_results_after_restart(
    db, library_repo, chunk_repo, document_repo, populated_library
):
    """End-to-end test: Insert data, simulate restart, verify search works."""
    library, original_chunks, _ = populated_library

    # ====== SIMULATE RESTART ======
    # Create completely new index manager and recovery service
    new_index_manager = IndexManager(library_repo)
    recovery_service = IndexRecoveryService(library_repo, chunk_repo, new_index_manager)

    # Recover indexes
    await recovery_service.recover_all_indexes()
    new_index_manager.mark_ready()

    # Create new search service with recovered index
    new_search_service = SearchService(library_repo, chunk_repo, document_repo, new_index_manager)

    # ====== VERIFY SEARCH WORKS ======
    # Search for all vectors (k=10, should return 4)
    search_request = SearchRequest(
        query_vector=[1.0, 0.0, 0.0],
        k=10,
    )

    results = await new_search_service.search(library.library_id, search_request)

    # Verify all 4 chunks are found
    assert len(results.results) == 4
    assert results.total == 4

    # Verify chunk IDs match
    result_ids = {r.chunk_id for r in results.results}
    original_ids = {c.chunk_id for c in original_chunks}
    assert result_ids == original_ids

    # Verify top result is closest to query
    assert results.results[0].content == "chunk 1"  # [1, 0, 0]
    assert results.results[0].score > 0.99  # Nearly perfect match
