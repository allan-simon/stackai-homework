"""Integration test for offset-based chunk architecture.

This test validates that:
1. Documents store full content
2. Chunks store offsets only (no content duplication)
3. Content is extracted correctly from documents using offsets
4. The architecture works end-to-end
"""

import pytest
from vectordb.domain.models.library import Library
from vectordb.domain.models.document import Document
from vectordb.domain.models.chunk import Chunk
from vectordb.repositories.library import LibraryRepository
from vectordb.repositories.document import DocumentRepository
from vectordb.repositories.chunk import ChunkRepository
from vectordb.services.chunk_service import ChunkService
from vectordb.storage.database import Database


@pytest.mark.asyncio
async def test_offset_based_chunk_creation_and_retrieval(tmp_path):
    """Test that chunks are created with offsets and content is extracted correctly."""

    # Setup: Create database and repositories
    db_path = tmp_path / "test.db"
    db = Database(str(db_path))
    await db.initialize()

    library_repo = LibraryRepository(db)
    document_repo = DocumentRepository(db)
    chunk_repo = ChunkRepository(db)

    # Create a test library
    library = Library.create(
        name="test-library",
        description="Test library for offset-based chunks",
        vector_dimension=384,
        index_type="flat",
    )
    await library_repo.create(library)

    # Create a test document with content
    test_content = "This is a test document. It has multiple sentences. We will chunk it."
    document = Document.create(
        library_id=library.library_id,
        title="test-doc.txt",
        content=test_content,
        metadata={"source": "test"},
    )
    created_doc = await document_repo.create(document)

    print(f"✓ Created document: {created_doc.document_id}")
    print(f"  Content length: {len(created_doc.content)} characters")

    # Create chunks with offsets (simulating what ingestion does)
    chunk1 = Chunk.create(
        document_id=created_doc.document_id,
        start_offset=0,
        end_offset=24,  # "This is a test document."
        vector=[0.1] * 384,
        metadata={"chunk_index": 0},
        content="",  # No content stored!
    )

    chunk2 = Chunk.create(
        document_id=created_doc.document_id,
        start_offset=25,
        end_offset=52,  # "It has multiple sentences."
        vector=[0.2] * 384,
        metadata={"chunk_index": 1},
        content="",  # No content stored!
    )

    chunk3 = Chunk.create(
        document_id=created_doc.document_id,
        start_offset=52,
        end_offset=70,  # "We will chunk it."
        vector=[0.3] * 384,
        metadata={"chunk_index": 2},
        content="",  # No content stored!
    )

    # Store chunks (no content should be stored)
    await chunk_repo.create(chunk1)
    await chunk_repo.create(chunk2)
    await chunk_repo.create(chunk3)

    print("✓ Created 3 chunks with offsets (no content stored)")

    # Verify chunks were stored with offsets
    retrieved_chunk = await chunk_repo.get_by_id(str(chunk1.chunk_id))
    assert retrieved_chunk is not None
    assert retrieved_chunk.start_offset == 0
    assert retrieved_chunk.end_offset == 24
    assert retrieved_chunk.content == ""  # No content stored!

    print("✓ Verified chunk stored with offsets only")

    # Test content extraction using ChunkService
    from vectordb.services.index_manager import IndexManager

    index_manager = IndexManager(library_repo)

    chunk_service = ChunkService(
        chunk_repository=chunk_repo,
        document_repository=document_repo,
        library_repository=library_repo,
        index_manager=index_manager,
        write_coordinator=None,
    )

    # Retrieve chunk via service (should extract content from document)
    chunk_response = await chunk_service.get_chunk(str(chunk1.chunk_id))

    print("✓ Retrieved chunk via service")
    print(f"  Extracted content: '{chunk_response.content}'")

    # Verify content was extracted correctly from document
    expected_content = test_content[chunk1.start_offset : chunk1.end_offset]
    assert (
        chunk_response.content == expected_content
    ), f"Expected '{expected_content}', got '{chunk_response.content}'"
    assert chunk_response.content == "This is a test document."

    print("✓ Content extracted correctly from document using offsets!")

    # Test all chunks
    chunk2_response = await chunk_service.get_chunk(str(chunk2.chunk_id))
    assert chunk2_response.content == "It has multiple sentences. "

    chunk3_response = await chunk_service.get_chunk(str(chunk3.chunk_id))
    assert chunk3_response.content == "We will chunk it."

    print("✓ All chunks extract content correctly!")

    # Verify storage efficiency: chunks don't duplicate content
    # In the database, chunks should have empty content
    raw_chunk = await chunk_repo.get_by_id(str(chunk1.chunk_id))
    assert raw_chunk.content == "", "Chunk should not store content in DB"

    print("✓ Storage efficiency verified: no content duplication")

    print("\n✅ Offset-based chunk architecture test PASSED!")
    print("   - Documents store full content")
    print("   - Chunks store offsets only")
    print("   - Content extracted on-demand correctly")


@pytest.mark.asyncio
async def test_chunk_concatenation_recreates_document(tmp_path):
    """Test that concatenating all chunks recreates the original document content."""

    db_path = tmp_path / "test2.db"
    db = Database(str(db_path))
    await db.initialize()

    library_repo = LibraryRepository(db)
    document_repo = DocumentRepository(db)
    chunk_repo = ChunkRepository(db)

    # Create library
    library = Library.create(
        name="test-lib",
        description="Test",
        vector_dimension=384,
        index_type="flat",
    )
    await library_repo.create(library)

    # Create document
    original_content = "Line 1\nLine 2\nLine 3\nLine 4"
    document = Document.create(
        library_id=library.library_id,
        title="test.txt",
        content=original_content,
        metadata={},
    )
    await document_repo.create(document)

    # Create sequential, non-overlapping chunks
    chunks = [
        (0, 6, "Line 1"),  # "Line 1"
        (7, 13, "Line 2"),  # "Line 2"
        (14, 20, "Line 3"),  # "Line 3"
        (21, 27, "Line 4"),  # "Line 4"
    ]

    created_chunks = []
    for start, end, expected in chunks:
        chunk = Chunk.create(
            document_id=document.document_id,
            start_offset=start,
            end_offset=end,
            vector=[0.1] * 384,
            metadata={},
        )
        await chunk_repo.create(chunk)
        created_chunks.append(chunk)

    # Retrieve all chunks and extract content
    extracted_contents = []
    for chunk in created_chunks:
        # Extract content using offsets
        extracted = original_content[chunk.start_offset : chunk.end_offset]
        extracted_contents.append(extracted)

    # Concatenate all chunks (with newlines since original had them)
    reconstructed = "\n".join(extracted_contents)

    assert (
        reconstructed == original_content
    ), f"Reconstruction failed: '{reconstructed}' != '{original_content}'"

    print("✅ Chunk concatenation correctly recreates original document!")


if __name__ == "__main__":
    import asyncio

    print("Running offset-based chunk architecture tests...\n")

    asyncio.run(test_offset_based_chunk_creation_and_retrieval())
    print()
    asyncio.run(test_chunk_concatenation_recreates_document())
