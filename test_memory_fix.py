#!/usr/bin/env python3
"""
Test the memory fix for large file sets.

This test simulates the 209 file scenario that caused OOM.
"""

import asyncio
import io
import os
import tempfile
import zipfile
from pathlib import Path

from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from temporalio import activity

from src.ingestion.workflows.activities import (
    chunk_files,
    detect_content_types,
    unzip_file,
)
from src.ingestion.workflows.document_ingestion_workflow import (
    DocumentIngestionInput,
    DocumentIngestionWorkflow,
)


# Mock activities
@activity.defn(name="generate_embeddings")
async def mock_generate_embeddings(chunked_files):
    """Mock embedding generation"""
    embedded_chunks = []
    total = 0
    for file_dict in chunked_files:
        for idx, chunk in enumerate(file_dict["chunks"]):
            embedded_chunks.append(
                {
                    "file_path": file_dict["file_path"],
                    "chunk_index": idx,
                    "chunk_content": chunk,
                    "embedding": [0.1] * 384,
                    "metadata": file_dict["chunk_metadata"][idx],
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
    """Mock indexing"""
    return {
        "indexed_count": len(embedded_chunks),
        "failed_count": 0,
        "library_id": library_id,
        "document_ids": [f"doc_{i}" for i in range(len(embedded_chunks))],
    }


def create_large_test_zip(num_files: int = 209) -> Path:
    """
    Create a test ZIP with many files to simulate the OOM scenario.

    Args:
        num_files: Number of files to create (default: 209, the original OOM case)
    """
    sample_python = """
def function_{idx}():
    \"\"\"Function {idx} for testing.\"\"\"
    result = 0
    for i in range(100):
        result += i
    return result

class Class_{idx}:
    \"\"\"Class {idx} for testing.\"\"\"

    def __init__(self):
        self.value = {idx}

    def method_{idx}(self):
        \"\"\"Method {idx}.\"\"\"
        return self.value * 2
"""

    sample_text = """
This is test document {idx}. It contains multiple paragraphs
to test the text chunking functionality. The chunker should split
this into reasonable chunks while respecting paragraph boundaries.

Here's another paragraph with some more content to make sure we have
enough text to create multiple chunks. The sliding window should handle
this gracefully.

This is the third paragraph to ensure we have sufficient content for
proper testing of the memory optimizations.
"""

    print(f"Creating test ZIP with {num_files} files...")
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        # Create mix of Python and text files
        for i in range(num_files // 2):
            zip_file.writestr(f"src/file_{i}.py", sample_python.format(idx=i))

        for i in range(num_files // 2, num_files):
            zip_file.writestr(f"docs/doc_{i}.txt", sample_text.format(idx=i))

    # Write to temporary file
    temp_file = tempfile.NamedTemporaryFile(mode="wb", suffix=".zip", delete=False)
    temp_file.write(zip_buffer.getvalue())
    temp_file.close()

    print(f"Created test ZIP: {temp_file.name}")
    return Path(temp_file.name)


async def test_large_file_set():
    """Test processing 209 files without OOM."""
    num_files = 209
    print(f"\n{'='*60}")
    print(f"Testing ingestion of {num_files} files (OOM scenario)")
    print(f"{'='*60}\n")

    zip_path = create_large_test_zip(num_files)

    try:
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue="ingestion-queue",
                workflows=[DocumentIngestionWorkflow],
                activities=[
                    unzip_file,
                    detect_content_types,
                    chunk_files,
                    mock_generate_embeddings,
                    mock_index_chunks,
                ],
            ):
                print("Starting workflow...")
                handle = await env.client.start_workflow(
                    DocumentIngestionWorkflow.run,
                    DocumentIngestionInput(
                        file_path=str(zip_path),
                        library_id="test-library",
                        user_id="test-user",
                    ),
                    id="test-large-file-set",
                    task_queue="ingestion-queue",
                )

                # Monitor progress
                print("\nMonitoring progress:")
                for i in range(10):
                    status = await handle.query(DocumentIngestionWorkflow.get_status)
                    print(
                        f"  [{i+1}/10] Step: {status['current_step']}, "
                        f"Progress: {status['progress']}%, "
                        f"Files: {status['files_processed']}, "
                        f"Chunks: {status['chunks_created']}"
                    )
                    await asyncio.sleep(0.2)

                # Wait for completion
                result = await handle.result()
                final_status = await handle.query(DocumentIngestionWorkflow.get_status)

                print(f"\n{'='*60}")
                print("Results:")
                print(f"  Status: {result.status}")
                print(f"  Files processed: {result.files_processed}/{num_files}")
                print(f"  Chunks created: {result.chunks_created}")
                print(f"  Errors: {len(result.errors)}")
                print(f"  Final progress: {final_status['progress']}%")
                print(f"{'='*60}\n")

                # Verify success
                assert result.status == "success", f"Workflow failed: {result.status}"
                assert (
                    result.files_processed == num_files
                ), f"Expected {num_files} files, got {result.files_processed}"
                assert result.chunks_created > 0, "No chunks created"
                assert len(result.errors) == 0, f"Unexpected errors: {result.errors}"

                print("✅ Test PASSED - processed 209 files without OOM!")

    finally:
        os.unlink(zip_path)
        print("Cleaned up test ZIP")


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("MEMORY FIX VERIFICATION TEST")
    print("=" * 60)
    asyncio.run(test_large_file_set())
    print("\n✅ All checks passed - memory fix works!\n")
