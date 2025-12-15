"""
Document Ingestion Workflow

This Temporal workflow orchestrates the entire document ingestion process:
1. Unzip uploaded file
2. Detect content types (text, code, markdown) - TODO PR 4
3. Apply adaptive chunking - TODO PR 4
4. Generate embeddings - TODO PR 5
5. Index via VectorDB API - TODO PR 5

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

    file_path: str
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
        workflow.logger.info(f"Starting document ingestion workflow for file: {input.file_path}")
        self._status = "running"

        try:
            # Step 1: Unzip the file with zip bomb protection
            self._current_step = "unzipping"
            workflow.logger.info("Step 1: Unzipping file...")

            unzip_result_data = await workflow.execute_activity(
                "unzip_file",
                input.file_path,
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

            # Step 3: Apply adaptive chunking
            self._current_step = "chunking"
            workflow.logger.info("Step 3: Chunking files...")

            chunking_result_data = await workflow.execute_activity(
                "chunk_files",
                args=[unzip_result_data["extract_dir"], detection_result_data["detected_files"]],
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=2),
                    maximum_interval=timedelta(seconds=30),
                ),
            )

            # Track chunking errors
            self._chunking_errors = len(chunking_result_data["failed_files"])
            if chunking_result_data["failed_files"]:
                for error in chunking_result_data["failed_files"]:
                    self._errors.append(
                        f"Chunking failed for {error['file_path']}: {error['error_message']}"
                    )
                workflow.logger.warning(f"Chunking: {self._chunking_errors} files failed")

            workflow.logger.info(
                f"Chunking complete: {chunking_result_data['files_processed']} succeeded, "
                f"{self._chunking_errors} failed, {chunking_result_data['total_chunks']} chunks created"
            )

            self._chunks_created = chunking_result_data["total_chunks"]
            self._current_progress = 60  # Chunking complete

            # Step 4: Generate embeddings via Cohere API
            self._current_step = "generating_embeddings"
            workflow.logger.info("Step 4: Generating embeddings...")

            embedding_result_data = await workflow.execute_activity(
                "generate_embeddings",
                chunking_result_data["chunked_files"],
                start_to_close_timeout=timedelta(minutes=30),
                heartbeat_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=5),
                    maximum_interval=timedelta(seconds=60),
                ),
            )

            # Track embedding errors
            self._embedding_errors = len(embedding_result_data["failed_chunks"])
            if embedding_result_data["failed_chunks"]:
                for error in embedding_result_data["failed_chunks"]:
                    self._errors.append(
                        f"Embedding failed for {error['file_path']}: {error['error_message']}"
                    )
                workflow.logger.warning(f"Embedding: {self._embedding_errors} chunks failed")

            self._embeddings_created = embedding_result_data["total_embeddings"]
            workflow.logger.info(
                f"Embedding complete: {self._embeddings_created} embeddings created, "
                f"{self._embedding_errors} failed"
            )

            self._current_progress = 80  # Embeddings complete

            # Step 5: Index via VectorDB API
            self._current_step = "indexing"
            workflow.logger.info("Step 5: Indexing chunks...")

            indexing_result_data = await workflow.execute_activity(
                "index_chunks",
                args=[embedding_result_data["embedded_chunks"], input.library_id],
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=2),
                    maximum_interval=timedelta(seconds=30),
                ),
            )

            # Track indexing results
            self._chunks_indexed = indexing_result_data["indexed_count"]
            self._indexing_errors = indexing_result_data["failed_count"]

            if self._indexing_errors > 0:
                self._errors.append(f"Indexing failed for {self._indexing_errors} chunks")
                workflow.logger.warning(f"Indexing: {self._indexing_errors} chunks failed")

            workflow.logger.info(
                f"Indexing complete: {self._chunks_indexed} chunks indexed, "
                f"{self._indexing_errors} failed"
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
