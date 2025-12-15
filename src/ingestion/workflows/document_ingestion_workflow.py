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
    from .activities import ChunkingResult, ContentDetectionResult, UnzipResult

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
        self._errors: list[str] = []
        self._current_step = "starting"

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

            unzip_result: UnzipResult = await workflow.execute_activity(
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
                f"Unzip complete: {unzip_result.file_count} files, "
                f"{unzip_result.total_size / 1024 / 1024:.1f} MB"
            )

            self._files_processed = unzip_result.file_count

            # Step 2: Detect content types (LLM-based)
            self._current_step = "detecting_content"
            workflow.logger.info("Step 2: Detecting content types...")

            detection_result: ContentDetectionResult = await workflow.execute_activity(
                "detect_content_types",
                args=[unzip_result.extract_dir, unzip_result.files],
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=2),
                    maximum_interval=timedelta(seconds=30),
                ),
            )

            workflow.logger.info(
                f"Content detection complete: {detection_result.total_files} files analyzed"
            )

            # Step 3: Apply adaptive chunking
            self._current_step = "chunking"
            workflow.logger.info("Step 3: Chunking files...")

            chunking_result: ChunkingResult = await workflow.execute_activity(
                "chunk_files",
                args=[unzip_result.extract_dir, detection_result.detected_files],
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RetryPolicy(
                    maximum_attempts=3,
                    initial_interval=timedelta(seconds=2),
                    maximum_interval=timedelta(seconds=30),
                ),
            )

            workflow.logger.info(
                f"Chunking complete: {chunking_result.total_chunks} chunks created"
            )

            self._chunks_created = chunking_result.total_chunks

            # TODO PR 5: Step 4 - Generate embeddings
            # TODO PR 5: Step 5 - Index via VectorDB API

            self._status = "completed"
            self._current_step = "done"

            return DocumentIngestionResult(
                status="success",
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
        """Query to get current workflow status (called from API)"""
        return {
            "status": self._status,
            "current_step": self._current_step,
            "files_processed": self._files_processed,
            "chunks_created": self._chunks_created,
            "errors": self._errors,
        }

    @workflow.signal
    def cancel(self) -> None:
        """Signal to cancel the workflow (called from API)"""
        workflow.logger.info("Workflow cancellation requested")
        self._status = "cancelled"
        # TODO: Implement cleanup logic if needed
