#!/usr/bin/env python3
"""
Memory profiling script for ingestion chunking

Profiles memory usage of the chunking process without Temporal overhead.
Run with: python profile_memory.py <path_to_extracted_files>
"""

import gc
import os
import sys
import tracemalloc
from typing import List


def format_bytes(bytes_value):
    """Format bytes to human-readable format"""
    for unit in ["B", "KB", "MB", "GB"]:
        if bytes_value < 1024.0:
            return f"{bytes_value:.2f} {unit}"
        bytes_value /= 1024.0
    return f"{bytes_value:.2f} TB"


def get_memory_usage():
    """Get current memory usage"""
    current, peak = tracemalloc.get_traced_memory()
    return current, peak


def simulate_content_detection(files: List[str]) -> List[dict]:
    """Simulate content type detection"""
    detected_files = []

    for file_path in files:
        ext = file_path.lower().split(".")[-1] if "." in file_path else ""
        if ext == "py":
            content_type = "code-python"
        elif ext in ["js", "ts", "jsx", "tsx"]:
            content_type = "code-javascript"
        else:
            content_type = "text"

        detected_files.append(
            {
                "file_path": file_path,
                "content_type": content_type,
                "confidence": 0.95,
            }
        )

    return detected_files


def simulate_chunking(extract_dir: str, detected_files: List[dict]) -> dict:
    """
    Simulate the chunking process with memory tracking
    """
    from src.ingestion.services.code_chunker import CodeChunker
    from src.ingestion.services.text_chunker import TextChunker

    print(f"\n{'='*60}")
    print(f"Starting chunking simulation for {len(detected_files)} files")
    print(f"{'='*60}\n")

    code_chunker = CodeChunker()
    text_chunker = TextChunker()

    chunked_files = []
    total_chunks = 0
    files_processed = 0

    # Track memory at key points
    memory_snapshots = []
    start_mem, _ = get_memory_usage()
    memory_snapshots.append(("Start", start_mem))

    for idx, detected_file in enumerate(detected_files, 1):
        full_path = os.path.join(extract_dir, detected_file["file_path"])

        if not os.path.exists(full_path):
            print(f"Warning: File not found: {full_path}")
            continue

        try:
            # Read file content
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            # Chunk based on content type
            if detected_file["content_type"] == "code-python":
                code_chunks = code_chunker.chunk_python(content, detected_file["file_path"])
                chunks = [chunk.content for chunk in code_chunks]
                metadata = [
                    {
                        "type": chunk.chunk_type,
                        "name": chunk.name,
                        "line_start": chunk.line_start,
                        "line_end": chunk.line_end,
                    }
                    for chunk in code_chunks
                ]
                del code_chunks
            else:
                text_chunks = text_chunker.chunk_text(content, detected_file["file_path"])
                chunks = [chunk.content for chunk in text_chunks]
                metadata = [
                    {
                        "type": "text",
                        "char_start": chunk.char_start,
                        "char_end": chunk.char_end,
                        "chunk_index": chunk.chunk_index,
                    }
                    for chunk in text_chunks
                ]
                del text_chunks

            del content

            chunked_files.append(
                {
                    "file_path": detected_file["file_path"],
                    "chunks": chunks,
                    "chunk_metadata": metadata,
                }
            )

            total_chunks += len(chunks)
            files_processed += 1

            # Track memory every 10 files
            if idx % 10 == 0:
                gc.collect()
                current_mem, peak_mem = get_memory_usage()
                memory_snapshots.append((f"After {idx} files", current_mem))
                print(
                    f"[{idx:3d}/{len(detected_files)}] "
                    f"Memory: {format_bytes(current_mem)} (peak: {format_bytes(peak_mem)}) | "
                    f"Total chunks: {total_chunks} | "
                    f"File: {detected_file['file_path'][:50]}..."
                )

        except Exception as e:
            print(f"Error processing {detected_file['file_path']}: {e}")

    # Final memory check
    gc.collect()
    final_mem, peak_mem = get_memory_usage()
    memory_snapshots.append(("Final (before return)", final_mem))

    # Calculate total data size
    total_chunk_bytes = sum(sum(len(chunk) for chunk in cf["chunks"]) for cf in chunked_files)

    print(f"\n{'='*60}")
    print("Chunking complete:")
    print(f"  Files processed: {files_processed}")
    print(f"  Total chunks: {total_chunks}")
    print(f"  Total chunk data: {format_bytes(total_chunk_bytes)}")
    print(f"  Peak memory: {format_bytes(peak_mem)}")
    print(f"  Final memory: {format_bytes(final_mem)}")
    print(f"  Memory overhead: {format_bytes(final_mem - total_chunk_bytes)}")
    print(f"  Overhead ratio: {final_mem / total_chunk_bytes:.2f}x")
    print(f"{'='*60}\n")

    print("\nMemory progression:")
    for label, mem in memory_snapshots:
        print(f"  {label:30s}: {format_bytes(mem)}")

    return {
        "chunked_files": chunked_files,
        "total_chunks": total_chunks,
        "files_processed": files_processed,
        "total_chunk_bytes": total_chunk_bytes,
        "peak_memory": peak_mem,
        "final_memory": final_mem,
    }


def main():
    if len(sys.argv) < 2:
        print("Usage: python profile_memory.py <path_to_extracted_files>")
        print("\nExample: python profile_memory.py /tmp/ingestion_abc123")
        sys.exit(1)

    extract_dir = sys.argv[1]

    if not os.path.isdir(extract_dir):
        print(f"Error: {extract_dir} is not a directory")
        sys.exit(1)

    print(f"Scanning directory: {extract_dir}")

    # Collect all files
    all_files = []
    for root, dirs, files in os.walk(extract_dir):
        for file in files:
            file_path_abs = os.path.join(root, file)
            rel_path = os.path.relpath(file_path_abs, extract_dir)
            all_files.append(rel_path)

    print(f"Found {len(all_files)} files")

    if not all_files:
        print("No files found to process")
        sys.exit(0)

    # Start memory tracking
    tracemalloc.start()

    # Simulate detection
    print("\n--- Phase 1: Content Detection ---")
    detected_files = simulate_content_detection(all_files)
    print(f"Detected content types for {len(detected_files)} files")

    # Simulate chunking
    print("\n--- Phase 2: Chunking ---")
    simulate_chunking(extract_dir, detected_files)

    # Stop tracking
    tracemalloc.stop()

    print("\n✅ Profiling complete!")


if __name__ == "__main__":
    main()
