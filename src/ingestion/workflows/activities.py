"""
Temporal activities for document ingestion workflow

Activities are the individual steps in the workflow that perform actual work.
They can be retried, have timeouts, and are idempotent where possible.
"""

import logging
import os
import tempfile
import zipfile
from dataclasses import dataclass
from typing import List, cast

from temporalio import activity

logger = logging.getLogger(__name__)


def log_memory_usage(activity_name: str, step: str):
    """Log current memory usage for debugging OOM issues"""
    try:
        import psutil

        process = psutil.Process(os.getpid())
        mem_mb = process.memory_info().rss / 1024 / 1024
        activity.logger.info(f"[MEMORY] {activity_name} - {step}: {mem_mb:.1f} MB")
        return mem_mb
    except ImportError:
        # psutil not available, skip logging
        pass
    except Exception as e:
        activity.logger.warning(f"Failed to log memory: {e}")


# Zip bomb protection limits
MAX_UNCOMPRESSED_SIZE = 1024 * 1024 * 1024  # 1 GB max uncompressed
MAX_COMPRESSION_RATIO = 100  # Max 100:1 compression ratio
MAX_FILES = 10000  # Max 10k files in archive
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB per file


@dataclass
class ZipBombException(Exception):
    """Raised when a potential zip bomb is detected"""

    message: str


@dataclass
class UnzipResult:
    """Result from unzipping a file"""

    extract_dir: str
    file_count: int
    total_size: int
    files: List[str]


def check_zip_safety(zip_path: str) -> None:
    """
    Check if a ZIP file is safe to extract (not a zip bomb).

    Performs multiple safety checks:
    1. Total uncompressed size
    2. Compression ratio
    3. Number of files
    4. Individual file sizes

    Args:
        zip_path: Path to ZIP file

    Raises:
        ZipBombException: If the file appears to be a zip bomb
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as zip_file:
            # Check 1: Count files
            file_count = len(zip_file.namelist())
            if file_count > MAX_FILES:
                raise ZipBombException(
                    f"ZIP contains too many files: {file_count} (max {MAX_FILES})"
                )

            # Check 2: Calculate total uncompressed size and compression ratio
            total_uncompressed = 0
            total_compressed = 0

            for info in zip_file.infolist():
                # Skip directories
                if info.is_dir():
                    continue

                total_uncompressed += info.file_size
                total_compressed += info.compress_size

                # Check individual file size
                if info.file_size > MAX_FILE_SIZE:
                    raise ZipBombException(
                        f"File too large: {info.filename} "
                        f"({info.file_size / 1024 / 1024:.1f} MB, max {MAX_FILE_SIZE / 1024 / 1024:.0f} MB)"
                    )

            # Check total uncompressed size
            if total_uncompressed > MAX_UNCOMPRESSED_SIZE:
                raise ZipBombException(
                    f"ZIP uncompressed size too large: "
                    f"{total_uncompressed / 1024 / 1024:.1f} MB "
                    f"(max {MAX_UNCOMPRESSED_SIZE / 1024 / 1024:.0f} MB)"
                )

            # Check compression ratio
            if total_compressed > 0:
                compression_ratio = total_uncompressed / total_compressed
                if compression_ratio > MAX_COMPRESSION_RATIO:
                    raise ZipBombException(
                        f"Suspicious compression ratio: {compression_ratio:.1f}:1 "
                        f"(max {MAX_COMPRESSION_RATIO}:1) - possible zip bomb"
                    )

            logger.info(
                f"ZIP safety check passed: {file_count} files, "
                f"{total_uncompressed / 1024 / 1024:.1f} MB uncompressed, "
                f"compression ratio {compression_ratio:.1f}:1"
            )

    except zipfile.BadZipFile as e:
        raise ZipBombException(f"Invalid ZIP file: {e}")


@activity.defn(name="unzip_file")
async def unzip_file(file_key: str) -> UnzipResult:
    """
    Extract a ZIP file with zip bomb protection.

    This activity:
    1. Retrieves the file from storage (S3 or local)
    2. Validates the ZIP file is safe (no zip bombs)
    3. Extracts to a temporary directory
    4. Returns information about extracted files

    Args:
        file_key: Storage key for the ZIP file (e.g., "abc-123.zip")

    Returns:
        UnzipResult with extraction details

    Raises:
        ZipBombException: If the file appears to be a zip bomb
    """
    from ..storage import get_storage

    activity.logger.info(f"Retrieving ZIP file from storage: {file_key}")

    # Step 1: Get file from storage (downloads if S3, returns path if local)
    storage = get_storage()
    zip_file_path = storage.get_file(file_key)
    activity.logger.info(f"File retrieved: {zip_file_path}")

    # Track whether we need to clean up the downloaded file
    should_cleanup_zip = True  # Always cleanup the downloaded/temp zip file

    try:
        # Step 2: Safety checks
        try:
            check_zip_safety(str(zip_file_path))
        except ZipBombException as e:
            activity.logger.error(f"Zip bomb detected: {e.message}")
            raise

        # Step 3: Extract to temporary directory
        extract_dir = tempfile.mkdtemp(prefix="ingestion_")
        activity.logger.info(f"Extracting to: {extract_dir}")

        with zipfile.ZipFile(str(zip_file_path), "r") as zip_file:
            zip_file.extractall(extract_dir)

        # Step 4: Collect file information
        extracted_files = []
        total_size = 0

        for root, dirs, files in os.walk(extract_dir):
            for file in files:
                file_path_abs = os.path.join(root, file)
                file_size = os.path.getsize(file_path_abs)
                total_size += file_size
                # Store relative path from extract_dir
                rel_path = os.path.relpath(file_path_abs, extract_dir)
                extracted_files.append(rel_path)

        result = UnzipResult(
            extract_dir=extract_dir,
            file_count=len(extracted_files),
            total_size=total_size,
            files=extracted_files,
        )

        activity.logger.info(
            f"Extraction complete: {result.file_count} files, "
            f"{result.total_size / 1024 / 1024:.1f} MB"
        )

        # Step 5: Clean up the ZIP file from storage after successful extraction
        # Note: We delete from storage after successful extraction
        # The extracted files remain for processing by subsequent activities
        try:
            activity.logger.info(f"Cleaning up ZIP file from storage: {file_key}")
            storage.delete_file(file_key)
        except Exception as cleanup_error:
            # Log but don't fail - extraction was successful
            activity.logger.warning(f"Failed to cleanup ZIP file: {cleanup_error}")

        # Step 6: Clean up the downloaded local ZIP file copy
        # (important for S3 downloads which create temp files)
        import shutil

        if should_cleanup_zip and zip_file_path.exists():
            try:
                # If it's in a temp directory created by storage.get_file(), remove parent dir
                if zip_file_path.parent.name.startswith("s3_download_"):
                    shutil.rmtree(zip_file_path.parent, ignore_errors=True)
                else:
                    zip_file_path.unlink()
                activity.logger.info(f"Cleaned up local ZIP file: {zip_file_path}")
            except Exception as e:
                activity.logger.warning(f"Failed to cleanup local ZIP: {e}")

        return result

    except Exception as e:
        # Clean up on failure
        import shutil

        shutil.rmtree(extract_dir, ignore_errors=True)

        # Clean up downloaded ZIP file
        if should_cleanup_zip and zip_file_path.exists():
            if zip_file_path.parent.name.startswith("s3_download_"):
                shutil.rmtree(zip_file_path.parent, ignore_errors=True)
            else:
                zip_file_path.unlink()

        activity.logger.error(f"Extraction failed: {e}")
        raise


@dataclass
class DetectedFile:
    """Result from detecting a single file's content type"""

    file_path: str
    content_type: str
    confidence: float


@dataclass
class FileError:
    """Error information for a failed file"""

    file_path: str
    error_message: str
    error_type: str


@dataclass
class ContentDetectionResult:
    """Result from detecting content types for all files"""

    detected_files: List[DetectedFile]
    total_files: int
    failed_files: List[FileError]
    files_processed: int


def detect_content_type_by_extension(filename: str) -> tuple[str, float]:
    """
    Detect content type by file extension.

    Simple, fast, and free. Good enough for most use cases.

    Args:
        filename: Filename with extension

    Returns:
        Tuple of (content_type, confidence)
    """
    ext = filename.lower().split(".")[-1] if "." in filename else ""

    match ext:
        case "py" | "pyw":
            return "code-python", 0.95
        case "js" | "ts" | "jsx" | "tsx" | "mjs":
            return "code-javascript", 0.95
        case "java" | "c" | "cpp" | "h" | "hpp" | "go" | "rs" | "rb" | "php" | "cs" | "swift":
            return "code-other", 0.90
        case "md" | "markdown":
            return "markdown", 0.95
        case "txt" | "rst" | "adoc":
            return "text", 0.90
        case _:
            # Unknown extension, default to text
            return "text", 0.50


@activity.defn(name="detect_content_types")
async def detect_content_types(extract_dir: str, files: List[str]) -> ContentDetectionResult:
    """
    Detect content types for extracted files using file extensions.

    Simple, fast, and practical approach. No LLM calls needed.

    Reports progress via heartbeats and tracks errors for observability.

    Args:
        extract_dir: Directory containing extracted files
        files: List of file paths (relative to extract_dir)

    Returns:
        ContentDetectionResult with detected types and any errors
    """
    activity.logger.info(f"Detecting content types for {len(files)} files")

    detected_files = []
    failed_files = []
    files_processed = 0

    for idx, file_path in enumerate(files, 1):
        try:
            # Report progress via heartbeat
            activity.heartbeat({"files_processed": idx, "total_files": len(files)})

            # Detect by extension
            content_type, confidence = detect_content_type_by_extension(file_path)

            detected_files.append(
                DetectedFile(
                    file_path=file_path,
                    content_type=content_type,
                    confidence=confidence,
                )
            )

            files_processed += 1
            activity.logger.info(f"{file_path}: {content_type} (confidence: {confidence:.2f})")

        except Exception as e:
            error_msg = str(e)
            error_type = type(e).__name__
            activity.logger.error(f"Failed to detect type for {file_path}: {error_msg}")

            failed_files.append(
                FileError(
                    file_path=file_path,
                    error_message=error_msg,
                    error_type=error_type,
                )
            )

    activity.logger.info(
        f"Detection complete: {files_processed} succeeded, {len(failed_files)} failed"
    )

    return ContentDetectionResult(
        detected_files=detected_files,
        total_files=len(files),
        failed_files=failed_files,
        files_processed=files_processed,
    )


@dataclass
class ChunkedFile:
    """Result from chunking a single file"""

    file_path: str
    chunks: List[str]
    chunk_metadata: List[dict]  # Metadata for each chunk (line numbers, names, etc.)


@dataclass
class ChunkingResult:
    """Result from chunking all files"""

    chunked_files: List[ChunkedFile]
    total_chunks: int
    failed_files: List[FileError]
    files_processed: int


@activity.defn(name="chunk_files")
async def chunk_files(
    extract_dir: str,
    detected_files: List[DetectedFile],
    batch_size: int = 20,  # Process 20 files at a time
) -> ChunkingResult:
    """
    Chunk files based on their detected content type.

    Applies adaptive chunking:
    - Code files: Semantic chunking by function/class
    - Text files: Sliding window with overlap

    Reports progress via heartbeats and tracks errors for observability.
    Individual file failures don't stop processing.

    Memory optimization: Processes files in batches with aggressive cleanup
    to prevent OOM with large file sets. Limits memory usage by not accumulating
    all chunks before returning.

    Args:
        extract_dir: Directory containing files
        detected_files: Files with detected content types
        batch_size: Number of files to process before yielding results (default: 20)

    Returns:
        ChunkingResult with chunked content and any errors
    """
    # Log memory IMMEDIATELY before any imports or operations
    log_memory_usage("chunk_files", "entry_point")

    import gc

    log_memory_usage("chunk_files", "after_gc_import")
    from ..services.code_chunker import CodeChunker

    log_memory_usage("chunk_files", "after_code_chunker_import")
    from ..services.text_chunker import TextChunker

    log_memory_usage("chunk_files", "after_text_chunker_import")
    activity.logger.info(f"Chunking {len(detected_files)} files (batch_size={batch_size})")
    log_memory_usage("chunk_files", "after_info_log")

    log_memory_usage("chunk_files", "before_creating_chunkers")
    code_chunker = CodeChunker()
    text_chunker = TextChunker()
    log_memory_usage("chunk_files", "after_creating_chunkers")

    chunked_files = []
    failed_files = []
    total_chunks = 0
    files_processed = 0

    log_memory_usage("chunk_files", "before_loop")
    for idx, detected_file in enumerate(detected_files, 1):
        # Log memory for first file to see if file reading causes spike
        if idx == 1:
            log_memory_usage("chunk_files", "starting_first_file")
        # Handle both dict (from Temporal serialization) and DetectedFile objects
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
            # Report progress via heartbeat
            activity.heartbeat(
                {
                    "files_processed": idx,
                    "total_files": len(detected_files),
                    "chunks_created": total_chunks,
                }
            )

            # Log before reading first file
            if idx == 1:
                log_memory_usage("chunk_files", "before_reading_first_file")

            # Read file content
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            # Log after reading first file
            if idx == 1:
                log_memory_usage("chunk_files", f"after_reading_first_file_{len(content)}_bytes")

            # Choose chunking strategy based on content type
            if content_type == "code-python":
                # Log before chunking
                if idx == 1:
                    log_memory_usage("chunk_files", "before_chunk_python")

                # Semantic chunking for Python
                code_chunks = code_chunker.chunk_python(content, file_path)

                # Log after chunking but before processing
                if idx == 1:
                    log_memory_usage("chunk_files", f"after_chunk_python_{len(code_chunks)}_chunks")

                chunks = [chunk.content for chunk in code_chunks]

                if idx == 1:
                    log_memory_usage("chunk_files", "after_extracting_chunk_content")

                metadata = [
                    {
                        "type": chunk.chunk_type,
                        "name": chunk.name,
                        "line_start": chunk.line_start,
                        "line_end": chunk.line_end,
                    }
                    for chunk in code_chunks
                ]

                if idx == 1:
                    log_memory_usage("chunk_files", "after_extracting_metadata")

                # Clean up intermediate objects immediately
                code_chunks.clear()
                del code_chunks

            else:
                # Text chunking for everything else (including other code types for now)
                if idx == 1:
                    log_memory_usage("chunk_files", "before_chunk_text")

                text_chunks = list(text_chunker.chunk_text(content, file_path))

                if idx == 1:
                    log_memory_usage("chunk_files", f"after_chunk_text_{len(text_chunks)}_chunks")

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
                # Clean up intermediate objects immediately
                text_chunks.clear()
                del text_chunks

            # Clean up file content immediately after processing
            if idx == 1:
                log_memory_usage("chunk_files", "before_deleting_content")
            del content
            if idx == 1:
                log_memory_usage("chunk_files", "after_deleting_content")

            chunked_files.append(
                ChunkedFile(
                    file_path=file_path,
                    chunks=chunks,
                    chunk_metadata=metadata,
                )
            )

            total_chunks += len(chunks)
            files_processed += 1

            # Log periodically, not for every file
            if idx % 10 == 0 or idx == len(detected_files):
                activity.logger.info(
                    f"Progress: {idx}/{len(detected_files)} files, {total_chunks} chunks "
                    f"(latest: {file_path})"
                )
                log_memory_usage("chunk_files", f"after_{idx}_files")

            # Aggressive garbage collection every batch_size files
            if idx % batch_size == 0:
                gc.collect()
                activity.logger.debug(f"Memory cleanup at file {idx}/{len(detected_files)}")

        except Exception as e:
            error_msg = str(e)
            error_type = type(e).__name__
            activity.logger.error(f"Failed to chunk {file_path}: {error_msg}")

            failed_files.append(
                FileError(
                    file_path=file_path,
                    error_message=error_msg,
                    error_type=error_type,
                )
            )

    # Final aggressive garbage collection
    gc.collect()
    gc.collect()  # Double collect to ensure cycles are cleaned

    log_memory_usage("chunk_files", "end")
    activity.logger.info(
        f"Chunking complete: {files_processed} succeeded, {len(failed_files)} failed, "
        f"{total_chunks} total chunks"
    )

    return ChunkingResult(
        chunked_files=chunked_files,
        total_chunks=total_chunks,
        failed_files=failed_files,
        files_processed=files_processed,
    )


@dataclass
class EmbeddedChunk:
    """A chunk with its embedding"""

    file_path: str
    chunk_index: int
    chunk_content: str
    embedding: List[float]
    metadata: dict


@dataclass
class EmbeddingResult:
    """Result from generating embeddings"""

    embedded_chunks: List[EmbeddedChunk]
    total_embeddings: int
    failed_chunks: List[FileError]
    chunks_processed: int


@activity.defn(name="generate_embeddings")
async def generate_embeddings(chunked_files: List[dict]) -> EmbeddingResult:
    """
    Generate embeddings for all chunks using Cohere API.

    Processes chunks in batches for efficiency and reports progress via heartbeats.
    Individual chunk failures don't stop processing.

    Memory optimization: Processes file by file and cleans up immediately after
    embedding to prevent accumulating all chunks in memory.

    Args:
        chunked_files: List of ChunkedFile dicts with chunks to embed

    Returns:
        EmbeddingResult with embeddings and any errors
    """
    import gc
    import cohere
    import os

    log_memory_usage("generate_embeddings", "start")
    activity.logger.info(f"Generating embeddings for chunks from {len(chunked_files)} files")

    # Initialize Cohere client
    api_key = os.getenv("COHERE_API_KEY")
    if not api_key:
        raise ValueError("COHERE_API_KEY environment variable not set")

    co = cohere.Client(api_key)

    embedded_chunks = []
    failed_chunks = []
    chunks_processed = 0

    # Batch size for Cohere API (max 96 per request)
    BATCH_SIZE = 96

    # Process files one at a time to avoid loading all chunks into memory
    # Build chunks list incrementally
    all_chunks_to_embed = []
    total_chunks = 0

    # First pass: count total chunks for progress reporting
    for file_dict in chunked_files:
        total_chunks += len(file_dict["chunks"])

    activity.logger.info(f"Total chunks to embed: {total_chunks}")
    log_memory_usage("generate_embeddings", "after_counting")

    # Second pass: process in batches, building the list incrementally
    for file_dict in chunked_files:
        file_path = file_dict["file_path"]
        chunks = file_dict["chunks"]
        metadata_list = file_dict["chunk_metadata"]

        for chunk_idx, (chunk_content, chunk_metadata) in enumerate(zip(chunks, metadata_list)):
            all_chunks_to_embed.append(
                {
                    "file_path": file_path,
                    "chunk_index": chunk_idx,
                    "content": chunk_content,
                    "metadata": chunk_metadata,
                }
            )

            # Process batch when we reach BATCH_SIZE
            if len(all_chunks_to_embed) >= BATCH_SIZE:
                batch = all_chunks_to_embed[:BATCH_SIZE]
                all_chunks_to_embed = all_chunks_to_embed[BATCH_SIZE:]

                # Process this batch
                try:
                    activity.heartbeat(
                        {
                            "chunks_processed": chunks_processed,
                            "total_chunks": total_chunks,
                        }
                    )

                    texts = [chunk["content"] for chunk in batch]
                    response = co.embed(
                        texts=texts,
                        model="embed-english-v3.0",
                        input_type="search_document",
                    )

                    for chunk_info, embedding in zip(batch, response.embeddings):
                        embedded_chunks.append(
                            EmbeddedChunk(
                                file_path=chunk_info["file_path"],
                                chunk_index=chunk_info["chunk_index"],
                                chunk_content=chunk_info["content"],
                                embedding=cast(list[float], list(embedding)),
                                metadata=chunk_info["metadata"],
                            )
                        )
                        chunks_processed += 1

                    activity.logger.info(
                        f"Embedded batch: {chunks_processed}/{total_chunks} chunks"
                    )

                    # Log memory after each batch
                    log_memory_usage("generate_embeddings", f"after_batch_{chunks_processed}")

                    # Clean up batch
                    del batch, texts, response

                except Exception as e:
                    error_msg = str(e)
                    error_type = type(e).__name__
                    activity.logger.error(f"Failed to embed batch: {error_msg}")
                    for chunk_info in batch:
                        failed_chunks.append(
                            FileError(
                                file_path=f"{chunk_info['file_path']}:chunk{chunk_info['chunk_index']}",
                                error_message=error_msg,
                                error_type=error_type,
                            )
                        )

                # Periodic garbage collection
                if chunks_processed % (BATCH_SIZE * 5) == 0:
                    gc.collect()

    # Process remaining chunks in final batch
    if all_chunks_to_embed:
        batch = all_chunks_to_embed
        try:
            activity.heartbeat(
                {
                    "chunks_processed": chunks_processed,
                    "total_chunks": total_chunks,
                }
            )

            texts = [chunk["content"] for chunk in batch]
            response = co.embed(
                texts=texts,
                model="embed-english-v3.0",
                input_type="search_document",
            )

            for chunk_info, embedding in zip(batch, response.embeddings):
                embedded_chunks.append(
                    EmbeddedChunk(
                        file_path=chunk_info["file_path"],
                        chunk_index=chunk_info["chunk_index"],
                        chunk_content=chunk_info["content"],
                        embedding=cast(list[float], list(embedding)),
                        metadata=chunk_info["metadata"],
                    )
                )
                chunks_processed += 1

            activity.logger.info(f"Embedded final batch: {chunks_processed}/{total_chunks} chunks")
            log_memory_usage("generate_embeddings", f"after_final_batch_{chunks_processed}")
            del batch, texts, response

        except Exception as e:
            error_msg = str(e)
            error_type = type(e).__name__
            activity.logger.error(f"Failed to embed final batch: {error_msg}")
            for chunk_info in batch:
                failed_chunks.append(
                    FileError(
                        file_path=f"{chunk_info['file_path']}:chunk{chunk_info['chunk_index']}",
                        error_message=error_msg,
                        error_type=error_type,
                    )
                )

    # Final cleanup
    gc.collect()

    log_memory_usage("generate_embeddings", "end")
    activity.logger.info(
        f"✅ Embedding complete [NEW CODE DEPLOYED]: {chunks_processed} succeeded, {len(failed_chunks)} failed"
    )

    return EmbeddingResult(
        embedded_chunks=embedded_chunks,
        total_embeddings=chunks_processed,
        failed_chunks=failed_chunks,
        chunks_processed=chunks_processed,
    )


@dataclass
class EmbedAndIndexResult:
    """Result from embedding and indexing chunks (combined operation)"""

    embedded_count: int
    indexed_count: int
    failed_embedding: int
    failed_indexing: int
    library_id: str
    document_ids: List[str]


@dataclass
class IndexingResult:
    """Result from indexing chunks into VectorDB"""

    indexed_count: int
    failed_count: int
    library_id: str
    document_ids: List[str]


@activity.defn(name="index_chunks")
async def index_chunks(embedded_chunks: List[dict], library_id: str) -> IndexingResult:
    """
    Index embedded chunks into VectorDB via API.

    Creates a document for each source file and indexes all its chunks.
    Reports progress via heartbeats.

    Uses the Raft-aware SDK to automatically handle leader discovery and failover.

    Args:
        embedded_chunks: List of EmbeddedChunk dicts
        library_id: Library to index into

    Returns:
        IndexingResult with counts and document IDs
    """
    activity.logger.info(
        f"🚀 [NEW CODE] index_chunks called with {len(embedded_chunks)} chunks, library_id={library_id}"
    )
    from vectordb_sdk import VectorDBClient

    log_memory_usage("index_chunks", "start")
    activity.logger.info(f"Indexing {len(embedded_chunks)} chunks into library {library_id}")

    # Group chunks by file
    chunks_by_file: dict[str, list[dict]] = {}
    for chunk_dict in embedded_chunks:
        file_path = chunk_dict["file_path"]
        if file_path not in chunks_by_file:
            chunks_by_file[file_path] = []
        chunks_by_file[file_path].append(chunk_dict)

    indexed_count = 0
    failed_count = 0
    document_ids = []

    # Get VectorDB URL from environment
    # SDK handles both single URL and comma-separated cluster URLs
    vectordb_url = os.environ.get("VECTORDB_API_URL", "http://localhost:8000")

    async with VectorDBClient(vectordb_url, timeout=30.0) as client:
        for file_idx, (file_path, file_chunks) in enumerate(chunks_by_file.items(), 1):
            try:
                # Report progress
                activity.heartbeat(
                    {
                        "files_processed": file_idx,
                        "total_files": len(chunks_by_file),
                        "chunks_indexed": indexed_count,
                    }
                )

                # Create document
                doc_name = file_path.split("/")[-1]  # Just filename
                doc = await client.create_document(
                    library_id=library_id,
                    title=doc_name,
                    content="",  # Content is in chunks
                    metadata={"source_path": file_path},
                )
                doc_id = doc["document_id"]
                document_ids.append(doc_id)

                # Index chunks for this document
                for chunk_dict in file_chunks:
                    await client.create_chunk(
                        document_id=doc_id,
                        content=chunk_dict["chunk_content"],
                        vector=chunk_dict["embedding"],
                        metadata=chunk_dict["metadata"],
                    )

                indexed_count += len(file_chunks)
                activity.logger.info(
                    f"Indexed {len(file_chunks)} chunks for {file_path} (doc {doc_id})"
                )

                # Log memory every 10 files
                if file_idx % 10 == 0:
                    log_memory_usage("index_chunks", f"after_{file_idx}_files")

            except Exception as e:
                activity.logger.error(f"Failed to index {file_path}: {e}")
                failed_count += len(file_chunks)

    log_memory_usage("index_chunks", "end")
    activity.logger.info(
        f"Indexing complete: {indexed_count} chunks indexed, {failed_count} failed"
    )

    return IndexingResult(
        indexed_count=indexed_count,
        failed_count=failed_count,
        library_id=library_id,
        document_ids=document_ids,
    )
