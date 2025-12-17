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
from typing import Any, List, cast

from temporalio import activity

from ingestion.config import settings

logger = logging.getLogger(__name__)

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
class ChunkOffset:
    """Chunk defined by offsets into document content"""

    start_offset: int
    end_offset: int
    metadata: dict[str, Any]


@dataclass
class ChunkedFile:
    """Result from chunking a single file - now with document ID and offsets"""

    file_path: str
    document_id: str  # Document created in DB
    chunks: List[ChunkOffset]  # Offsets into document content, not full content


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
    library_id: str,
    batch_size: int = 20,  # Process 20 files at a time
) -> ChunkingResult:
    """
    Chunk files and create documents in the database.

    NEW DESIGN: Creates documents FIRST, then returns offsets instead of content.
    This reduces Temporal payload size and makes documents the single source of truth.

    Flow:
    1. Read file content
    2. Create document in VectorDB → get document_id
    3. Chunk content → get offsets
    4. Return document_id + offsets (NOT content)

    Applies adaptive chunking:
    - Code files: Semantic chunking by function/class
    - Text files: Sequential chunking (no overlap for exact reconstruction)

    Reports progress via heartbeats and tracks errors for observability.
    Individual file failures don't stop processing.

    Args:
        extract_dir: Directory containing files
        detected_files: Files with detected content types
        library_id: Library ID to create documents in
        batch_size: Number of files to process before yielding results (default: 20)

    Returns:
        ChunkingResult with document IDs and chunk offsets (no content duplication)
    """
    import gc
    import os
    from vectordb_sdk import VectorDBClient
    from ..services.code_chunker import CodeChunker
    from ..services.text_chunker import TextChunk, TextChunker

    activity.logger.info(
        f"Chunking {len(detected_files)} files in library {library_id} (batch_size={batch_size})"
    )

    code_chunker = CodeChunker()
    text_chunker = TextChunker(overlap=0)  # No overlap for exact reconstruction

    # Get VectorDB URL for document creation
    vectordb_url = os.environ.get("VECTORDB_API_URL", "http://localhost:8000")

    chunked_files = []
    failed_files = []
    total_chunks = 0
    files_processed = 0

    for idx, detected_file in enumerate(detected_files, 1):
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

            # Read file content
            with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()

            # Skip empty files - they can't be chunked or indexed
            if not content.strip():
                activity.logger.info(f"Skipping empty file: {file_path}")
                files_processed += 1
                continue

            # Extract file metadata
            file_stat = os.stat(full_path)
            file_size = file_stat.st_size
            # Use modification time as it's more reliable than creation time on Unix systems
            file_mtime = file_stat.st_mtime
            # Extract extension from filename
            file_extension = (
                os.path.splitext(file_path)[1] if "." in os.path.basename(file_path) else ""
            )

            # Create document FIRST - content is stored in DB
            async with VectorDBClient(vectordb_url, timeout=30.0) as client:
                # Use full path as title to ensure uniqueness within library
                # This prevents collisions when multiple files have the same name in different directories
                doc = await client.create_document(
                    library_id=library_id,
                    title=file_path,  # Use full path for uniqueness
                    content=content,  # Full file content
                    metadata={
                        "source_path": file_path,
                        "content_type": content_type,
                        "size": file_size,
                        "extension": file_extension,
                        "modification_time": file_mtime,
                        "full_path": file_path,
                    },
                )
                document_id = doc["document_id"]

            activity.logger.info(f"Created document {document_id} for {file_path}")

            # Choose chunking strategy based on content type
            # Return OFFSETS only, not content
            chunk_offsets = []

            if content_type == "code-python":
                # Semantic chunking for Python
                code_chunks = code_chunker.chunk_python(content, file_path)
                for chunk in code_chunks:
                    # Calculate character offsets for this chunk
                    # Note: code chunks have line numbers, need to convert to char offsets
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
                # Clean up
                code_chunks.clear()
                del code_chunks

            else:
                # Text chunking - already returns char offsets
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

            # Clean up file content immediately after processing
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

            # Log periodically, not for every file
            if idx % 10 == 0 or idx == len(detected_files):
                activity.logger.info(
                    f"Progress: {idx}/{len(detected_files)} files, {total_chunks} chunks "
                    f"(latest: {file_path})"
                )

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
    """A chunk with its embedding - now using offsets instead of content"""

    file_path: str
    document_id: str
    chunk_index: int
    start_offset: int
    end_offset: int
    embedding: List[float]
    metadata: dict[str, Any]


@dataclass
class EmbeddingResult:
    """Result from generating embeddings"""

    embedded_chunks: List[EmbeddedChunk]
    total_embeddings: int
    failed_chunks: List[FileError]
    chunks_processed: int


@activity.defn(name="generate_embeddings")
async def generate_embeddings(chunked_files: List[dict[str, Any]]) -> EmbeddingResult:
    """
    Generate embeddings for all chunks using Cohere API.

    NEW DESIGN: Fetches document content by ID and extracts chunks using offsets.
    This avoids passing full content through Temporal.

    Flow:
    1. Receive chunked_files with document_id + offsets
    2. Fetch document content from DB by document_id
    3. Extract chunk text using offsets
    4. Generate embeddings
    5. Return document_id + offsets + embeddings (no content)

    Processes chunks in batches for efficiency and reports progress via heartbeats.
    Individual chunk failures don't stop processing.

    Args:
        chunked_files: List of ChunkedFile dicts with document_id and chunk offsets

    Returns:
        EmbeddingResult with embeddings and offsets (no content duplication)
    """
    import gc
    import os
    import cohere
    from vectordb_sdk import VectorDBClient

    activity.logger.info(f"Generating embeddings for chunks from {len(chunked_files)} files")

    # Check if Cohere API key is available
    if not settings.cohere_api_key:
        activity.logger.warning("COHERE_API_KEY not set, skipping embedding generation")
        return EmbeddingResult(
            embedded_chunks=[],
            total_embeddings=0,
            failed_chunks=[],
            chunks_processed=0,
        )

    # Initialize Cohere client
    co = cohere.Client(settings.cohere_api_key)

    # Get VectorDB URL for fetching document content
    vectordb_url = os.environ.get("VECTORDB_API_URL", "http://localhost:8000")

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

    # Second pass: fetch documents and extract chunks by offset
    async with VectorDBClient(vectordb_url, timeout=30.0) as client:
        for file_dict in chunked_files:
            file_path = file_dict["file_path"]
            document_id = file_dict["document_id"]
            chunk_offsets = file_dict["chunks"]

            # Fetch document content from DB
            try:
                doc = await client.get_document(document_id)
                doc_content = doc["content"]
            except Exception as e:
                activity.logger.error(f"Failed to fetch document {document_id}: {e}")
                # Skip this file
                continue

            # Extract chunks using offsets
            for chunk_idx, chunk_offset in enumerate(chunk_offsets):
                # Handle both dict and dataclass formats
                if isinstance(chunk_offset, dict):
                    start = chunk_offset["start_offset"]
                    end = chunk_offset["end_offset"]
                    metadata = chunk_offset["metadata"]
                else:
                    start = chunk_offset.start_offset
                    end = chunk_offset.end_offset
                    metadata = chunk_offset.metadata

                # Extract chunk content from document
                chunk_content = doc_content[start:end]

                all_chunks_to_embed.append(
                    {
                        "file_path": file_path,
                        "document_id": document_id,
                        "chunk_index": chunk_idx,
                        "start_offset": start,
                        "end_offset": end,
                        "content": chunk_content,
                        "metadata": metadata,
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
                                document_id=chunk_info["document_id"],
                                chunk_index=chunk_info["chunk_index"],
                                start_offset=chunk_info["start_offset"],
                                end_offset=chunk_info["end_offset"],
                                embedding=cast(list[float], list(embedding)),
                                metadata=chunk_info["metadata"],
                            )
                        )
                        chunks_processed += 1

                    activity.logger.info(
                        f"Embedded batch: {chunks_processed}/{total_chunks} chunks"
                    )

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
                        document_id=chunk_info["document_id"],
                        chunk_index=chunk_info["chunk_index"],
                        start_offset=chunk_info["start_offset"],
                        end_offset=chunk_info["end_offset"],
                        embedding=cast(list[float], list(embedding)),
                        metadata=chunk_info["metadata"],
                    )
                )
                chunks_processed += 1

            activity.logger.info(f"Embedded final batch: {chunks_processed}/{total_chunks} chunks")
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

    activity.logger.info(
        f"Embedding complete: {chunks_processed} succeeded, {len(failed_chunks)} failed"
    )

    return EmbeddingResult(
        embedded_chunks=embedded_chunks,
        total_embeddings=chunks_processed,
        failed_chunks=failed_chunks,
        chunks_processed=chunks_processed,
    )


@dataclass
class IndexingResult:
    """Result from indexing chunks into VectorDB"""

    indexed_count: int
    failed_count: int
    library_id: str
    document_ids: List[str]


@activity.defn(name="index_chunks")
async def index_chunks(embedded_chunks: List[dict[str, Any]], library_id: str) -> IndexingResult:
    """
    Index embedded chunks into VectorDB via API.

    NEW DESIGN: Documents already created in chunk_files activity.
    Now we just create chunks with document_id + offsets + embeddings (NO content).

    Flow:
    1. Receive embedded chunks with document_id + offsets + embeddings
    2. Create chunks in DB with offsets only (content extracted on-the-fly later)
    3. Report indexing results

    Reports progress via heartbeats.
    Uses the Raft-aware SDK to automatically handle leader discovery and failover.

    Args:
        embedded_chunks: List of EmbeddedChunk dicts with offsets and embeddings
        library_id: Library to index into

    Returns:
        IndexingResult with counts and document IDs
    """
    from vectordb_sdk import VectorDBClient

    activity.logger.info(f"Indexing {len(embedded_chunks)} chunks into library {library_id}")

    # Group chunks by document (documents already created in chunk_files activity)
    chunks_by_doc: dict[str, list[dict[str, Any]]] = {}
    document_ids_set = set()

    for chunk_dict in embedded_chunks:
        document_id = chunk_dict["document_id"]
        document_ids_set.add(document_id)
        if document_id not in chunks_by_doc:
            chunks_by_doc[document_id] = []
        chunks_by_doc[document_id].append(chunk_dict)

    indexed_count = 0
    failed_count = 0
    document_ids = list(document_ids_set)

    # Get VectorDB URL from environment
    # SDK handles both single URL and comma-separated cluster URLs
    vectordb_url = os.environ.get("VECTORDB_API_URL", "http://localhost:8000")

    async with VectorDBClient(vectordb_url, timeout=30.0) as client:
        for doc_idx, (document_id, doc_chunks) in enumerate(chunks_by_doc.items(), 1):
            try:
                # Report progress
                activity.heartbeat(
                    {
                        "documents_processed": doc_idx,
                        "total_documents": len(chunks_by_doc),
                        "chunks_indexed": indexed_count,
                    }
                )

                # Batch replace all chunks for this document (faster than individual creates)
                chunks_payload = []
                for chunk_dict in doc_chunks:
                    chunks_payload.append(
                        {
                            "start_offset": chunk_dict["start_offset"],
                            "end_offset": chunk_dict["end_offset"],
                            "vector": chunk_dict["embedding"],
                            "metadata": chunk_dict["metadata"],
                        }
                    )

                # Use batch endpoint to create all chunks in one request
                await client.replace_all_chunks(document_id=document_id, chunks=chunks_payload)

                indexed_count += len(doc_chunks)
                activity.logger.info(
                    f"Indexed {len(doc_chunks)} chunks for document {document_id} (batch)"
                )

            except Exception as e:
                activity.logger.error(f"Failed to index chunks for document {document_id}: {e}")
                failed_count += len(doc_chunks)

    activity.logger.info(
        f"Indexing complete: {indexed_count} chunks indexed, {failed_count} failed"
    )

    return IndexingResult(
        indexed_count=indexed_count,
        failed_count=failed_count,
        library_id=library_id,
        document_ids=document_ids,
    )
