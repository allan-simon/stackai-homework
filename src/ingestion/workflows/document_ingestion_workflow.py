"""
Document Ingestion Workflow

This Temporal workflow orchestrates the entire document ingestion process:
1. Unzip uploaded file
2. Detect content types (text, code, markdown)
3. Apply adaptive chunking
4. Generate embeddings (Cohere API)
5. Index via VectorDB API

The workflow is durable and will survive crashes, retries, and long-running operations.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

# Import activity types (not the actual functions, just for type hints)
with workflow.unsafe.imports_passed_through():
    pass

logger = logging.getLogger(__name__)


@dataclass
class DocumentIngestionInput:
    """Input parameters for document ingestion workflow"""

    file_key: str  # File identifier in storage (e.g., "abc-123.zip")
    library_id: str
    user_id: str | None = None


@dataclass
class DocumentIngestionResult:
    """Result of document ingestion workflow"""

    status: str
    files_processed: int
    chunks_created: int
    errors: list[str]


@workflow.defn(name="DocumentIngestionWorkflow")
class DocumentIngestionWorkflow:
    """
    Orchestrates the document ingestion process.

    This workflow is durable and observable:
    - Survives crashes and restarts
    - Retries failed activities automatically
    - Provides progress updates via queries
    - Can be cancelled via signals
    """

    def __init__(self) -> None:
        self._status = "initializing"
        self._files_processed = 0
        self._chunks_created = 0
        self._embeddings_created = 0
        self._chunks_indexed = 0
        self._errors: list[str] = []
        self._current_step = "starting"
        self._current_progress = 0  # 0-100
        self._detection_errors = 0
        self._chunking_errors = 0
        self._embedding_errors = 0
        self._indexing_errors = 0

    @workflow.run
    async def run(self, input: DocumentIngestionInput) -> DocumentIngestionResult:
        """
        Main workflow execution.

        Args:
            input: Workflow input parameters

        Returns:
            DocumentIngestionResult with processing summary
        """
        workflow.logger.info(f"Starting document ingestion workflow for file: {input.file_key}")
        self._status = "running"

        try:
            # Step 1: Unzip the file with zip bomb protection
            self._current_step = "unzipping"
            workflow.logger.info("Step 1: Unzipping file...")

            unzip_result_data = await workflow.execute_activity(
                "unzip_file",
                input.file_key,
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=1),
                    maximum_interval=timedelta(seconds=10),
                ),
            )

            workflow.logger.info(
                f"Unzip complete: {unzip_result_data['file_count']} files, "
                f"{unzip_result_data['total_size'] / 1024 / 1024:.1f} MB"
            )

            self._files_processed = unzip_result_data["file_count"]
            self._current_progress = 25  # Unzip complete

            # Step 2: Detect content types (extension-based)
            self._current_step = "detecting_content"
            workflow.logger.info("Step 2: Detecting content types...")

            detection_result_data = await workflow.execute_activity(
                "detect_content_types",
                args=[unzip_result_data["extract_dir"], unzip_result_data["files"]],
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=2),
                    maximum_interval=timedelta(seconds=30),
                ),
            )

            # Track detection errors
            self._detection_errors = len(detection_result_data["failed_files"])
            if detection_result_data["failed_files"]:
                for error in detection_result_data["failed_files"]:
                    self._errors.append(
                        f"Detection failed for {error['file_path']}: {error['error_message']}"
                    )
                workflow.logger.warning(f"Content detection: {self._detection_errors} files failed")

            workflow.logger.info(
                f"Content detection complete: {detection_result_data['files_processed']} succeeded, "
                f"{self._detection_errors} failed"
            )

            self._current_progress = 50  # Detection complete

            # Step 3-5: Process files in batches to avoid memory issues
            # Instead of chunk -> embed -> index all at once, we process in batches
            self._current_step = "processing_batches"
            workflow.logger.info("Step 3-5: Processing files in batches...")

            # Batch size for processing (files per batch)
            # With MessagePack + Gzip compression, payloads are ~48 bytes/chunk compressed
            # Can handle much larger batches now. Starting conservative with 10 files.
            BATCH_SIZE = 10  # Process 10 files at a time
            detected_files = detection_result_data["detected_files"]
            total_files = len(detected_files)

            workflow.logger.info(f"Processing {total_files} files in batches of {BATCH_SIZE}")

            # Process batches
            for batch_start in range(0, total_files, BATCH_SIZE):
                batch_end = min(batch_start + BATCH_SIZE, total_files)
                batch_files = detected_files[batch_start:batch_end]
                batch_num = (batch_start // BATCH_SIZE) + 1
                total_batches = (total_files + BATCH_SIZE - 1) // BATCH_SIZE

                workflow.logger.info(
                    f"Processing batch {batch_num}/{total_batches} "
                    f"(files {batch_start+1}-{batch_end})"
                )

                # Step 3: Chunk this batch
                self._current_step = f"chunking_batch_{batch_num}"
                chunking_result_data = await workflow.execute_activity(
                    "chunk_files",
                    args=[unzip_result_data["extract_dir"], batch_files],
                    start_to_close_timeout=timedelta(minutes=5),
                    heartbeat_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(
                        maximum_attempts=3,
                        initial_interval=timedelta(seconds=2),
                        maximum_interval=timedelta(seconds=30),
                    ),
                )

                # Track chunking errors
                batch_chunking_errors = len(chunking_result_data["failed_files"])
                self._chunking_errors += batch_chunking_errors
                if chunking_result_data["failed_files"]:
                    for error in chunking_result_data["failed_files"]:
                        self._errors.append(
                            f"Chunking failed for {error['file_path']}: {error['error_message']}"
                        )

                batch_chunks_created = chunking_result_data["total_chunks"]
                self._chunks_created += batch_chunks_created

                # Log which files were processed and their chunk counts
                for file_dict in chunking_result_data["chunked_files"]:
                    file_name = file_dict["file_path"].split("/")[-1]
                    num_chunks = len(file_dict["chunks"])
                    workflow.logger.info(f"  📄 {file_name}: {num_chunks} chunks")

                workflow.logger.info(
                    f"Batch {batch_num}: {chunking_result_data['files_processed']} files chunked, "
                    f"{batch_chunks_created} chunks created"
                )

                # Step 4: Generate embeddings for this batch
                self._current_step = f"embedding_batch_{batch_num}"
                workflow.logger.info(f"🟢 About to call generate_embeddings for batch {batch_num}")

                try:
                    embedding_result_data = await workflow.execute_activity(
                        "generate_embeddings",
                        chunking_result_data["chunked_files"],
                        start_to_close_timeout=timedelta(minutes=10),
                        heartbeat_timeout=timedelta(seconds=30),
                        retry_policy=RetryPolicy(
                            maximum_attempts=3,
                            initial_interval=timedelta(seconds=5),
                            maximum_interval=timedelta(seconds=60),
                        ),
                    )
                    workflow.logger.info(f"🟢 generate_embeddings returned for batch {batch_num}")
                    workflow.logger.info(f"🟢 Result type: {type(embedding_result_data)}")
                    workflow.logger.info(
                        f"🟢 Result keys: {list(embedding_result_data.keys()) if isinstance(embedding_result_data, dict) else 'NOT A DICT'}"
                    )
                except Exception as e:
                    workflow.logger.error(f"🔴 generate_embeddings failed: {type(e).__name__}: {e}")
                    raise

                # Track embedding errors
                try:
                    workflow.logger.info("🟢 Accessing failed_chunks...")
                    batch_embedding_errors = len(embedding_result_data["failed_chunks"])
                    workflow.logger.info(f"🟢 Got {batch_embedding_errors} failed chunks")
                except Exception as e:
                    workflow.logger.error(
                        f"🔴 Failed to access failed_chunks: {type(e).__name__}: {e}"
                    )
                    raise

                self._embedding_errors += batch_embedding_errors
                if embedding_result_data["failed_chunks"]:
                    for error in embedding_result_data["failed_chunks"]:
                        self._errors.append(
                            f"Embedding failed for {error['file_path']}: {error['error_message']}"
                        )

                try:
                    workflow.logger.info("🟢 Accessing total_embeddings...")
                    batch_embeddings = embedding_result_data["total_embeddings"]
                    workflow.logger.info(f"🟢 Got {batch_embeddings} total embeddings")
                except Exception as e:
                    workflow.logger.error(
                        f"🔴 Failed to access total_embeddings: {type(e).__name__}: {e}"
                    )
                    raise

                self._embeddings_created += batch_embeddings
                workflow.logger.info(f"Batch {batch_num}: {batch_embeddings} embeddings created")

                # Step 5: Index this batch
                self._current_step = f"indexing_batch_{batch_num}"
                workflow.logger.info(f"🔵 [NEW] About to index batch {batch_num}")
                workflow.logger.info(
                    f"🔵 [NEW] embedding_result_data keys: {list(embedding_result_data.keys())}"
                )
                workflow.logger.info(
                    f"Starting indexing for batch {batch_num}: "
                    f"{len(embedding_result_data['embedded_chunks'])} chunks"
                )
                try:
                    indexing_result_data = await workflow.execute_activity(
                        "index_chunks",
                        args=[embedding_result_data["embedded_chunks"], input.library_id],
                        start_to_close_timeout=timedelta(minutes=5),
                        heartbeat_timeout=timedelta(seconds=30),
                        retry_policy=RetryPolicy(
                            maximum_attempts=3,
                            initial_interval=timedelta(seconds=2),
                            maximum_interval=timedelta(seconds=30),
                        ),
                    )
                except Exception as e:
                    workflow.logger.error(
                        f"Failed to call index_chunks activity: {type(e).__name__}: {str(e)}"
                    )
                    raise

                # Track indexing results
                batch_indexed = indexing_result_data["indexed_count"]
                batch_index_errors = indexing_result_data["failed_count"]
                self._chunks_indexed += batch_indexed
                self._indexing_errors += batch_index_errors

                workflow.logger.info(f"Batch {batch_num}: {batch_indexed} chunks indexed")

                # Update progress based on batches completed
                batch_progress = (batch_end / total_files) * 30  # 30% of progress for this phase
                self._current_progress = 50 + int(batch_progress)

            workflow.logger.info(
                f"All batches complete: {self._files_processed} files, "
                f"{self._chunks_created} chunks, {self._embeddings_created} embeddings, "
                f"{self._chunks_indexed} indexed"
            )

            self._status = "completed"
            self._current_step = "done"
            self._current_progress = 100

            # Determine final status based on errors
            if self._errors:
                status = "partial_success" if self._chunks_created > 0 else "failed"
            else:
                status = "success"

            return DocumentIngestionResult(
                status=status,
                files_processed=self._files_processed,
                chunks_created=self._chunks_created,
                errors=self._errors,
            )

        except Exception as e:
            workflow.logger.error(f"Workflow failed: {e}")
            self._status = "failed"
            self._errors.append(str(e))

            return DocumentIngestionResult(
                status="failed",
                files_processed=self._files_processed,
                chunks_created=self._chunks_created,
                errors=self._errors,
            )

    @workflow.query
    def get_status(self) -> dict:
        """Query to get current workflow status with detailed progress (called from API)"""
        return {
            "status": self._status,
            "current_step": self._current_step,
            "progress": self._current_progress,  # 0-100
            "files_processed": self._files_processed,
            "chunks_created": self._chunks_created,
            "embeddings_created": self._embeddings_created,
            "chunks_indexed": self._chunks_indexed,
            "errors": self._errors,
            "detection_errors": self._detection_errors,
            "chunking_errors": self._chunking_errors,
            "embedding_errors": self._embedding_errors,
            "indexing_errors": self._indexing_errors,
            "total_errors": len(self._errors),
        }

    @workflow.signal
    def cancel(self) -> None:
        """Signal to cancel the workflow (called from API)"""
        workflow.logger.info("Workflow cancellation requested")
        self._status = "cancelled"
        # TODO: Implement cleanup logic if needed
