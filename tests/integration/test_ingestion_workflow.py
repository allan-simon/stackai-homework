"""Integration tests for document ingestion workflow.

Tests the complete ingestion pipeline including:
- Temporal workflow execution
- Activity heartbeats
- Error handling and resilience
- Progress tracking via queries
- Partial success scenarios
"""

import asyncio
import io
import os
import zipfile
from typing import Any, List

import pytest
from httpx import ASGITransport
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from temporalio import activity

from src.ingestion.storage import get_storage
from src.ingestion.workflows.activities import (
    ChunkOffset,
    ChunkedFile,
    ChunkingResult,
    FileError,
    detect_content_types,
    unzip_file,
)
from src.ingestion.workflows.document_ingestion_workflow import (
    DocumentIngestionInput,
    DocumentIngestionWorkflow,
)
from vectordb.main import app
from vectordb_sdk import VectorDBClient


# Mock activities for testing (don't need real API calls)
@activity.defn(name="generate_embeddings")
async def mock_generate_embeddings(chunked_files):
    """Mock embedding generation for tests - works with offset-based structure"""
    embedded_chunks = []
    total = 0
    for file_dict in chunked_files:
        # Handle both dict (from Temporal serialization) and ChunkedFile objects
        file_path = file_dict["file_path"] if isinstance(file_dict, dict) else file_dict.file_path
        document_id = (
            file_dict["document_id"] if isinstance(file_dict, dict) else file_dict.document_id
        )
        chunks = file_dict["chunks"] if isinstance(file_dict, dict) else file_dict.chunks

        for idx, chunk in enumerate(chunks):
            # chunk is a ChunkOffset object or dict with start_offset, end_offset, metadata
            if isinstance(chunk, dict):
                start_offset = chunk["start_offset"]
                end_offset = chunk["end_offset"]
                metadata = chunk.get("metadata", {})
            else:
                start_offset = chunk.start_offset
                end_offset = chunk.end_offset
                metadata = chunk.metadata

            embedded_chunks.append(
                {
                    "file_path": file_path,
                    "document_id": document_id,
                    "chunk_index": idx,
                    "start_offset": start_offset,
                    "end_offset": end_offset,
                    "embedding": [0.1] * 384,  # Mock embedding vector
                    "metadata": metadata,
                }
            )
            total += 1
    return {
        "embedded_chunks": embedded_chunks,
        "total_embeddings": total,
        "failed_chunks": [],
        "chunks_processed": total,
    }


@activity.defn(name="index_chunks")
async def mock_index_chunks(embedded_chunks, library_id):
    """Mock indexing for tests"""
    return {
        "indexed_count": len(embedded_chunks),
        "failed_count": 0,
        "library_id": library_id,
        "document_ids": [f"doc_{i}" for i in range(len(embedded_chunks))],
    }


@activity.defn(name="chunk_files")
async def mock_chunk_files_for_test(
    extract_dir: str,
    detected_files: List[dict[str, Any]],
    library_id: str,
    batch_size: int = 20,
) -> ChunkingResult:
    """
    Mock version of chunk_files that uses ASGI transport instead of HTTP.

    This mirrors the production chunk_files activity but uses the in-memory
    test database via ASGI transport instead of making real HTTP calls.
    """
    import gc
    from src.ingestion.services.code_chunker import CodeChunker
    from src.ingestion.services.text_chunker import TextChunk, TextChunker

    activity.logger.info(f"[TEST] Chunking {len(detected_files)} files in library {library_id}")

    code_chunker = CodeChunker()
    text_chunker = TextChunker(overlap=0)

    # Use ASGI transport for testing (no real HTTP server)
    transport = ASGITransport(app=app)

    chunked_files = []
    failed_files = []
    total_chunks = 0
    files_processed = 0

    for idx, detected_file in enumerate(detected_files, 1):
        file_path = (
            detected_file["file_path"]
            if isinstance(detected_file, dict)
            else detected_file.file_path
        )
        content_type = (
            detected_file["content_type"]
            if isinstance(detected_file, dict)
            else detected_file.content_type
        )

        full_path = os.path.join(extract_dir, file_path)

        try:
            activity.heartbeat(
                {
                    "files_processed": idx,
                    "total_files": len(detected_files),
                    "chunks_created": total_chunks,
                }
            )

            # Read file content
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            # Create document using ASGI transport (test mode)
            async with VectorDBClient(
                base_url="http://test", transport=transport, timeout=30.0
            ) as client:
                doc = await client.create_document(
                    library_id=library_id,
                    title=file_path,
                    content=content,
                    metadata={"source_path": file_path, "content_type": content_type},
                )
                document_id = doc["document_id"]

            activity.logger.info(f"[TEST] Created document {document_id} for {file_path}")

            # Choose chunking strategy
            chunk_offsets = []

            if content_type == "code-python":
                code_chunks = code_chunker.chunk_python(content, file_path)
                for chunk in code_chunks:
                    lines = content.split("\n")
                    start_offset = sum(len(line) + 1 for line in lines[: chunk.line_start - 1])
                    end_offset = start_offset + len(chunk.content)

                    chunk_offsets.append(
                        ChunkOffset(
                            start_offset=start_offset,
                            end_offset=end_offset,
                            metadata={
                                "type": chunk.chunk_type,
                                "name": chunk.name,
                                "line_start": chunk.line_start,
                                "line_end": chunk.line_end,
                            },
                        )
                    )
                code_chunks.clear()
                del code_chunks

            else:
                text_chunk: TextChunk
                for text_chunk in text_chunker.chunk_text(content, file_path):
                    chunk_offsets.append(
                        ChunkOffset(
                            start_offset=text_chunk.char_start,
                            end_offset=text_chunk.char_end,
                            metadata={
                                "type": "text",
                                "chunk_index": text_chunk.chunk_index,
                            },
                        )
                    )

            del content

            chunked_files.append(
                ChunkedFile(
                    file_path=file_path,
                    document_id=document_id,
                    chunks=chunk_offsets,
                )
            )

            total_chunks += len(chunk_offsets)
            files_processed += 1

            if idx % 10 == 0 or idx == len(detected_files):
                activity.logger.info(
                    f"[TEST] Progress: {idx}/{len(detected_files)} files, {total_chunks} chunks"
                )

            if idx % batch_size == 0:
                gc.collect()

        except Exception as e:
            error_msg = str(e)
            error_type = type(e).__name__
            activity.logger.error(f"[TEST] Failed to chunk {file_path}: {error_msg}")

            failed_files.append(
                FileError(
                    file_path=file_path,
                    error_message=error_msg,
                    error_type=error_type,
                )
            )

    gc.collect()
    gc.collect()

    activity.logger.info(
        f"[TEST] Chunking complete: {files_processed} succeeded, {len(failed_files)} failed, "
        f"{total_chunks} total chunks"
    )

    return ChunkingResult(
        chunked_files=chunked_files,
        total_chunks=total_chunks,
        failed_files=failed_files,
        files_processed=files_processed,
    )


@pytest.fixture
async def test_db(tmp_path):
    """Create a temporary test database for ingestion tests."""
    from vectordb.storage.database import initialize_database

    db_path = tmp_path / "test_ingestion.db"
    db = initialize_database(db_path)
    await db.initialize()
    yield db
    await db.close()


@pytest.fixture
def override_dependencies(test_db):
    """Override database and set up IndexManager for ingestion tests."""
    from vectordb.api import dependencies
    from vectordb.repositories.library import LibraryRepository
    from vectordb.services.index_manager import IndexManager

    # Override database
    app.dependency_overrides[dependencies.get_db] = lambda: test_db

    # Set up IndexManager in app.state
    library_repo = LibraryRepository(test_db)
    app.state.index_manager = IndexManager(library_repo)
    app.state.index_manager.mark_ready()  # Mark as ready for tests

    yield

    # Cleanup
    app.dependency_overrides.clear()
    if hasattr(app.state, "index_manager"):
        delattr(app.state, "index_manager")


@pytest.fixture
async def test_library(test_db, override_dependencies):
    """Create a test library for ingestion tests."""
    from vectordb.domain.models.library import Library
    from vectordb.repositories.library import LibraryRepository

    library_repo = LibraryRepository(test_db)
    library = Library.create(
        name="test-library",
        description="Library for ingestion testing",
        vector_dimension=384,
        index_type="flat",
    )
    library = await library_repo.create(library)
    return library


@pytest.fixture
async def temporal_env():
    """Create a Temporal test environment."""
    async with await WorkflowEnvironment.start_time_skipping() as env:
        yield env


@pytest.fixture
def create_test_zip():
    """Factory fixture to create test ZIP files with various content."""

    def _create_zip(files: dict[str, str]) -> str:
        """
        Create a ZIP file with the given files and save to storage.

        Args:
            files: Dict mapping file paths to content

        Returns:
            File key (storage identifier) for the created ZIP file
        """
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for file_path, content in files.items():
                zip_file.writestr(file_path, content)

        # Save to storage using storage abstraction
        import uuid

        file_key = f"test-{uuid.uuid4()}.zip"
        storage = get_storage()
        storage.save_file(zip_buffer.getvalue(), file_key)

        return file_key

    return _create_zip


@pytest.fixture
def sample_python_code():
    """Sample Python code for testing."""
    return '''
def hello_world():
    """Say hello to the world."""
    print("Hello, world!")
    return "success"

class Calculator:
    """A simple calculator."""

    def add(self, a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    def subtract(self, a: int, b: int) -> int:
        """Subtract two numbers."""
        return a - b
'''


@pytest.fixture
def sample_javascript_code():
    """Sample JavaScript code for testing."""
    return """
function greet(name) {
    console.log(`Hello, ${name}!`);
    return true;
}

class User {
    constructor(name, email) {
        this.name = name;
        this.email = email;
    }

    toString() {
        return `${this.name} <${this.email}>`;
    }
}
"""


@pytest.fixture
def sample_text():
    """Sample text for testing."""
    return """
This is a sample text document for testing the ingestion pipeline.

It contains multiple paragraphs to test the text chunking functionality.
The chunker should split this into reasonable chunks while respecting
paragraph boundaries.

Here's another paragraph with some more content to make sure we have
enough text to create multiple chunks. The sliding window should handle
this gracefully.
"""


@pytest.fixture
def sample_markdown():
    """Sample markdown for testing."""
    return """
# Test Document

This is a test markdown document.

## Section 1

Some content in section 1.

## Section 2

Some content in section 2.

- List item 1
- List item 2
- List item 3
"""


@pytest.mark.asyncio
async def test_successful_ingestion_all_files(
    temporal_env: WorkflowEnvironment,
    test_library,
    create_test_zip,
    sample_python_code,
    sample_javascript_code,
    sample_text,
    sample_markdown,
):
    """Test successful ingestion where all files are processed correctly."""
    # Create test ZIP with various file types
    test_files = {
        "code/main.py": sample_python_code,
        "code/app.js": sample_javascript_code,
        "docs/readme.txt": sample_text,
        "docs/guide.md": sample_markdown,
    }
    zip_path = create_test_zip(test_files)

    try:
        # Start worker
        async with Worker(
            temporal_env.client,
            task_queue="ingestion-queue",
            workflows=[DocumentIngestionWorkflow],
            activities=[
                unzip_file,
                detect_content_types,
                mock_chunk_files_for_test,
                mock_generate_embeddings,
                mock_index_chunks,
            ],
        ):
            # Execute workflow
            result = await temporal_env.client.execute_workflow(
                DocumentIngestionWorkflow.run,
                DocumentIngestionInput(
                    file_key=zip_path,
                    library_id=test_library.library_id,
                    user_id="test-user",
                ),
                id="test-ingestion-success",
                task_queue="ingestion-queue",
            )

            # Property: Workflow succeeds when all files are valid
            assert result.status == "success", "Should succeed with valid files"

            # Property: All files are processed
            assert result.files_processed == len(
                test_files
            ), f"Should process all {len(test_files)} files"

            # Property: Files produce chunks (at least one per file)
            assert result.chunks_created >= len(
                test_files
            ), f"Should create at least {len(test_files)} chunks (one per file minimum)"

            # Property: No errors when all files are valid
            assert len(result.errors) == 0, f"Should have no errors, but got: {result.errors}"

    finally:
        # Cleanup: try to delete from storage (best effort)
        # Note: successful workflows already delete the file, so this handles failures
        try:
            storage = get_storage()
            if storage.exists(zip_path):
                storage.delete_file(zip_path)
        except Exception:
            pass  # Best effort cleanup


@pytest.mark.asyncio
async def test_partial_failure_continues_processing(
    temporal_env: WorkflowEnvironment,
    test_library,
    create_test_zip,
    sample_python_code,
    sample_text,
):
    """Test that processing continues when individual files fail."""
    # Create ZIP with good files and one with invalid Python syntax
    # This will pass detection but fail during chunking
    invalid_python = "def broken syntax {\n  this is not valid python\n"

    test_files = {
        "good.py": sample_python_code,
        "good.txt": sample_text,
        "broken.py": invalid_python,  # Will fail AST parsing
    }
    zip_path = create_test_zip(test_files)

    try:
        async with Worker(
            temporal_env.client,
            task_queue="ingestion-queue",
            workflows=[DocumentIngestionWorkflow],
            activities=[
                unzip_file,
                detect_content_types,
                mock_chunk_files_for_test,
                mock_generate_embeddings,
                mock_index_chunks,
            ],
        ):
            result = await temporal_env.client.execute_workflow(
                DocumentIngestionWorkflow.run,
                DocumentIngestionInput(
                    file_key=zip_path,
                    library_id=test_library.library_id,
                    user_id="test-user",
                ),
                id="test-ingestion-partial",
                task_queue="ingestion-queue",
            )

            # Property: Workflow doesn't fail completely when one file is bad
            assert result.status in [
                "success",
                "partial_success",
            ], "Should not fail completely on one bad file"

            # Property: All files are accounted for (processed or failed)
            assert result.files_processed == len(
                test_files
            ), "Should process all files (even if some fail chunking)"

            # Property: Good files produce chunks despite bad file
            assert result.chunks_created > 0, "Should create chunks from good files"

            # Property: Errors contain file paths for debugging
            if result.errors:
                assert any(
                    "broken.py" in err or "file_path" in err.lower() for err in result.errors
                ), "Errors should reference the problematic file"

    finally:
        pass  # Cleanup handled by storage abstraction


@pytest.mark.asyncio
async def test_progress_tracking_via_queries(
    temporal_env: WorkflowEnvironment,
    test_library,
    create_test_zip,
    sample_python_code,
    sample_text,
):
    """Test that progress can be tracked via workflow queries during execution."""
    # Create a ZIP with multiple files
    files = {f"file_{i}.py": sample_python_code for i in range(10)}
    files.update({f"text_{i}.txt": sample_text for i in range(10)})

    zip_path = create_test_zip(files)

    try:
        async with Worker(
            temporal_env.client,
            task_queue="ingestion-queue",
            workflows=[DocumentIngestionWorkflow],
            activities=[
                unzip_file,
                detect_content_types,
                mock_chunk_files_for_test,
                mock_generate_embeddings,
                mock_index_chunks,
            ],
        ):
            # Start workflow (non-blocking)
            handle = await temporal_env.client.start_workflow(
                DocumentIngestionWorkflow.run,
                DocumentIngestionInput(
                    file_key=zip_path,
                    library_id=test_library.library_id,
                    user_id="test-user",
                ),
                id="test-ingestion-progress",
                task_queue="ingestion-queue",
            )

            # Poll for progress
            progress_snapshots = []
            for _ in range(5):
                status = await handle.query(DocumentIngestionWorkflow.get_status)
                progress_snapshots.append(status["progress"])
                await asyncio.sleep(0.1)

            # Wait for completion
            result = await handle.result()
            final_status = await handle.query(DocumentIngestionWorkflow.get_status)

            # Property: Progress should increase monotonically (never go backwards)
            assert progress_snapshots == sorted(
                progress_snapshots
            ), f"Progress went backwards: {progress_snapshots}"

            # Property: Progress should start low and end at 100
            assert progress_snapshots[0] <= 25, "Initial progress too high"
            assert final_status["progress"] == 100, "Final progress should be 100"

            # Property: Should make progress (not stuck at 0)
            assert any(p > 0 for p in progress_snapshots), "Progress never moved from 0"

            assert result.status == "success"

    finally:
        pass  # Cleanup handled by storage abstraction


@pytest.mark.asyncio
async def test_error_tracking_details(
    temporal_env: WorkflowEnvironment,
    test_library,
    create_test_zip,
    sample_python_code,
):
    """Test that errors are tracked with detailed information."""
    # Create ZIP with invalid Python that will fail AST parsing
    invalid_python = "def broken syntax here"

    zip_path = create_test_zip(
        {
            "good.py": sample_python_code,
            "broken.py": invalid_python,
        }
    )

    try:
        async with Worker(
            temporal_env.client,
            task_queue="ingestion-queue",
            workflows=[DocumentIngestionWorkflow],
            activities=[
                unzip_file,
                detect_content_types,
                mock_chunk_files_for_test,
                mock_generate_embeddings,
                mock_index_chunks,
            ],
        ):
            handle = await temporal_env.client.start_workflow(
                DocumentIngestionWorkflow.run,
                DocumentIngestionInput(
                    file_key=zip_path,
                    library_id=test_library.library_id,
                    user_id="test-user",
                ),
                id="test-ingestion-errors",
                task_queue="ingestion-queue",
            )

            result = await handle.result()

            # Get final status with error details
            status = await handle.query(DocumentIngestionWorkflow.get_status)

            # Should have processed both files (detection doesn't fail)
            assert result.files_processed == 2

            # Should track which files had issues
            assert "total_errors" in status
            assert "detection_errors" in status
            assert "chunking_errors" in status

    finally:
        pass  # Cleanup handled by storage abstraction


@pytest.mark.asyncio
async def test_different_file_types_chunking(
    temporal_env: WorkflowEnvironment,
    test_library,
    create_test_zip,
    sample_python_code,
    sample_javascript_code,
    sample_markdown,
):
    """Test that different file types are chunked appropriately."""
    test_files = {
        "code.py": sample_python_code,
        "code.js": sample_javascript_code,
        "doc.md": sample_markdown,
    }
    zip_path = create_test_zip(test_files)

    try:
        async with Worker(
            temporal_env.client,
            task_queue="ingestion-queue",
            workflows=[DocumentIngestionWorkflow],
            activities=[
                unzip_file,
                detect_content_types,
                mock_chunk_files_for_test,
                mock_generate_embeddings,
                mock_index_chunks,
            ],
        ):
            result = await temporal_env.client.execute_workflow(
                DocumentIngestionWorkflow.run,
                DocumentIngestionInput(
                    file_key=zip_path,
                    library_id=test_library.library_id,
                    user_id="test-user",
                ),
                id="test-ingestion-types",
                task_queue="ingestion-queue",
            )

            # Property: Different file types don't cause failures
            assert result.status == "success", "Should handle multiple file types"

            # Property: All files processed regardless of type
            assert result.files_processed == len(
                test_files
            ), f"Should process all {len(test_files)} file types"

            # Property: Each file produces at least one chunk
            assert result.chunks_created >= len(
                test_files
            ), "Each file should produce at least one chunk"

            # Property: No errors when files are valid
            assert len(result.errors) == 0, "Valid files of different types should not error"

    finally:
        pass  # Cleanup handled by storage abstraction


@pytest.mark.asyncio
async def test_empty_zip_handling(
    temporal_env: WorkflowEnvironment,
    test_library,
    create_test_zip,
):
    """Test handling of empty ZIP files."""
    zip_path = create_test_zip({})  # Empty ZIP

    try:
        async with Worker(
            temporal_env.client,
            task_queue="ingestion-queue",
            workflows=[DocumentIngestionWorkflow],
            activities=[
                unzip_file,
                detect_content_types,
                mock_chunk_files_for_test,
                mock_generate_embeddings,
                mock_index_chunks,
            ],
        ):
            result = await temporal_env.client.execute_workflow(
                DocumentIngestionWorkflow.run,
                DocumentIngestionInput(
                    file_key=zip_path,
                    library_id=test_library.library_id,
                    user_id="test-user",
                ),
                id="test-ingestion-empty",
                task_queue="ingestion-queue",
            )

            # Should handle gracefully
            assert result.files_processed == 0
            assert result.chunks_created == 0

    finally:
        pass  # Cleanup handled by storage abstraction
