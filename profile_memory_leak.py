#!/usr/bin/env python3
"""
Memory profiling script to identify the leak in ingestion worker.

This simulates the actual ingestion flow with real embeddings to see where memory goes.
"""

import gc
import os
import sys
import tracemalloc
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

import psutil


def get_memory_mb():
    """Get current process memory usage in MB"""
    process = psutil.Process(os.getpid())
    return process.memory_info().rss / 1024 / 1024


def profile_chunking():
    """Profile memory usage during chunking"""
    from ingestion.services.code_chunker import CodeChunker

    print("\n" + "=" * 60)
    print("PROFILING: Chunking")
    print("=" * 60)

    mem_before = get_memory_mb()
    print(f"Memory before: {mem_before:.1f} MB")

    # Read some real files
    chunker = CodeChunker()
    all_chunks = []

    src_dir = Path(__file__).parent / "src"
    py_files = list(src_dir.rglob("*.py"))[:30]  # 30 files like batch size

    print(f"Chunking {len(py_files)} files...")

    for py_file in py_files:
        try:
            with open(py_file, "r", encoding="utf-8") as f:
                content = f.read()

            chunks = chunker.chunk_python(content, str(py_file))
            all_chunks.extend(chunks)

        except Exception as e:
            print(f"  Error chunking {py_file}: {e}")

    mem_after = get_memory_mb()
    print(f"Memory after: {mem_after:.1f} MB")
    print(f"Memory delta: {mem_after - mem_before:.1f} MB")
    print(f"Total chunks: {len(all_chunks)}")
    print(f"Avg chunk size: {sum(len(c.content) for c in all_chunks) / len(all_chunks):.0f} chars")
    print(f"Max chunk size: {max(len(c.content) for c in all_chunks):.0f} chars")

    # Check if chunks are reasonable
    large_chunks = [c for c in all_chunks if len(c.content) > 5000]
    if large_chunks:
        print(f"\nWARNING: {len(large_chunks)} chunks > 5KB!")
        for c in large_chunks[:3]:
            print(f"  - {c.name}: {len(c.content)} chars")

    return all_chunks


def profile_embedding(chunks):
    """Profile memory usage during embedding generation"""
    import cohere

    print("\n" + "=" * 60)
    print("PROFILING: Embedding Generation")
    print("=" * 60)

    # Check if we have Cohere API key
    api_key = os.getenv("COHERE_API_KEY")
    if not api_key:
        print("COHERE_API_KEY not set, using mock embeddings")
        # Mock embeddings
        embedded = []
        for i, chunk in enumerate(chunks):
            embedded.append(
                {
                    "content": chunk.content,
                    "embedding": [0.1] * 1024,  # Real size!
                }
            )
        return embedded

    mem_before = get_memory_mb()
    print(f"Memory before: {mem_before:.1f} MB")

    co = cohere.Client(api_key)
    embedded_chunks = []

    BATCH_SIZE = 96
    total = len(chunks)

    print(f"Embedding {total} chunks in batches of {BATCH_SIZE}...")

    for i in range(0, total, BATCH_SIZE):
        batch = chunks[i : i + BATCH_SIZE]
        texts = [c.content for c in batch]

        try:
            response = co.embed(
                texts=texts,
                model="embed-english-v3.0",
                input_type="search_document",
            )

            for chunk, embedding in zip(batch, response.embeddings):
                embedded_chunks.append(
                    {
                        "content": chunk.content,
                        "embedding": list(embedding),
                    }
                )

            mem_current = get_memory_mb()
            print(
                f"  Batch {i//BATCH_SIZE + 1}: {len(embedded_chunks)} embedded, {mem_current:.1f} MB"
            )

        except Exception as e:
            print(f"  Error in batch {i//BATCH_SIZE + 1}: {e}")
            break

    mem_after = get_memory_mb()
    print(f"Memory after: {mem_after:.1f} MB")
    print(f"Memory delta: {mem_after - mem_before:.1f} MB")
    print(f"Total embeddings: {len(embedded_chunks)}")

    # Calculate expected size
    expected = len(embedded_chunks) * (2000 + 1024 * 4) / 1024 / 1024  # content + embedding
    print(f"Expected memory: ~{expected:.1f} MB")
    print(f"Actual delta: {mem_after - mem_before:.1f} MB")

    if mem_after - mem_before > expected * 2:
        print("\nWARNING: Memory usage is 2x expected! Possible leak.")

    return embedded_chunks


def profile_with_tracemalloc():
    """Use tracemalloc to find where memory is allocated"""
    print("\n" + "=" * 60)
    print("DETAILED MEMORY PROFILING WITH TRACEMALLOC")
    print("=" * 60)

    tracemalloc.start()

    # Run chunking
    chunks = profile_chunking()

    snapshot1 = tracemalloc.take_snapshot()
    print("\nTop 10 memory allocations after chunking:")
    for stat in snapshot1.statistics("lineno")[:10]:
        print(f"  {stat}")

    # Run embedding (with mocks if no API key)
    embedded = profile_embedding(chunks)

    snapshot2 = tracemalloc.take_snapshot()
    print("\nTop 10 NEW allocations after embedding:")
    top_stats = snapshot2.compare_to(snapshot1, "lineno")
    for stat in top_stats[:10]:
        print(f"  {stat}")

    # Clear everything
    del chunks
    del embedded
    gc.collect()
    gc.collect()

    snapshot3 = tracemalloc.take_snapshot()
    print("\nTop 10 allocations after cleanup:")
    for stat in snapshot3.statistics("lineno")[:10]:
        print(f"  {stat}")

    tracemalloc.stop()


def main():
    print("=" * 60)
    print("INGESTION WORKER MEMORY PROFILING")
    print("=" * 60)
    print(f"Process PID: {os.getpid()}")
    print(f"Initial memory: {get_memory_mb():.1f} MB")

    # Check for required packages
    try:
        import cohere  # noqa: F401
        import psutil  # noqa: F401
    except ImportError as e:
        print(f"\nError: {e}")
        print("Install required packages: pip install cohere psutil")
        return

    # Run profiling
    profile_with_tracemalloc()

    print("\n" + "=" * 60)
    print("PROFILING COMPLETE")
    print("=" * 60)
    print(f"Final memory: {get_memory_mb():.1f} MB")


if __name__ == "__main__":
    main()
