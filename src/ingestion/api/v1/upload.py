"""
Upload endpoint for document ingestion

Accepts ZIP files and triggers Temporal workflows for processing.
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from temporalio.client import Client

from ingestion.config import settings

from ...storage import get_storage

router = APIRouter(tags=["Ingestion"])


class UploadResponse(BaseModel):
    """Response from upload endpoint"""

    message: str
    workflow_id: str
    workflow_run_id: str
    status: str


async def get_temporal_client() -> Client:
    """
    Dependency to get Temporal client.

    In production, this would be a singleton/cached client.
    For now, we connect on each request.
    """
    try:
        # Use the same custom data converter as the worker
        from ...workflows.data_converter import create_data_converter

        data_converter = create_data_converter()
        client = await Client.connect(settings.temporal_host, data_converter=data_converter)
        return client
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Temporal server not available: {e}",
        )


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload ZIP file for ingestion",
    description="""
    Upload a ZIP file containing documents for ingestion.

    The ingestion workflow will:
    1. Extract the ZIP file (with zip bomb protection)
    2. Detect content type (text, code, markdown) using LLM - TODO PR 4
    3. Apply adaptive chunking strategy - TODO PR 4
    4. Generate embeddings via Cohere API - TODO PR 5
    5. Index via VectorDB API - TODO PR 5

    Returns a workflow ID that can be used to track progress.
    """,
)
async def upload_file(
    file: UploadFile = File(..., description="ZIP file containing documents"),
    library_id: str = Form(..., description="Library ID to upload documents into"),
    temporal_client: Client = Depends(get_temporal_client),
) -> UploadResponse:
    """
    Upload ZIP file for document ingestion.

    This endpoint accepts a ZIP file and triggers a Temporal workflow
    to process the documents. The workflow is durable and will survive
    crashes, retries, and long-running operations.

    Args:
        file: ZIP file upload
        library_id: Library to index documents into
        temporal_client: Temporal client (injected)

    Returns:
        UploadResponse with workflow ID for tracking
    """
    # Step 1: Validate file type
    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only ZIP files are supported",
        )

    # Step 2: Save file using storage abstraction
    # Generate unique file key
    file_id = str(uuid.uuid4())
    file_key = f"{file_id}.zip"

    # Get storage backend (auto-detects S3 vs local based on env)
    storage = get_storage()

    try:
        # Save uploaded file to storage
        contents = await file.read()
        storage.save_file(contents, file_key)

        # Step 3: Start Temporal workflow
        from ...workflows.document_ingestion_workflow import (
            DocumentIngestionInput,
            DocumentIngestionWorkflow,
        )

        workflow_id = f"ingest-{file_id}"

        workflow_input = DocumentIngestionInput(
            file_key=file_key,
            library_id=library_id,
            user_id=None,  # TODO: Get from auth in future
        )

        handle = await temporal_client.start_workflow(
            DocumentIngestionWorkflow.run,
            workflow_input,
            id=workflow_id,
            task_queue="ingestion-queue",
        )

        # Step 4: Return workflow ID
        return UploadResponse(
            message=f"File uploaded successfully: {file.filename}",
            workflow_id=workflow_id,
            workflow_run_id=handle.first_execution_run_id or workflow_id,
            status="accepted",
        )

    except Exception as e:
        # Clean up file on error if it was saved
        try:
            if storage.exists(file_key):
                storage.delete_file(file_key)
        except Exception:
            pass  # Best effort cleanup
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process upload: {e}",
        )


@router.get(
    "/status/{workflow_id}",
    summary="Get workflow status",
    description="Query the status of an ingestion workflow",
)
async def get_workflow_status(
    workflow_id: str,
    temporal_client: Client = Depends(get_temporal_client),
) -> dict[str, Any]:
    """
    Get the status of an ingestion workflow.

    Args:
        workflow_id: The workflow ID returned from upload
        temporal_client: Temporal client (injected)

    Returns:
        Workflow status including progress and errors
    """
    try:
        from ...workflows.document_ingestion_workflow import DocumentIngestionWorkflow

        handle = temporal_client.get_workflow_handle(workflow_id)

        # Query the workflow status
        status_result: dict[str, Any] = await handle.query(DocumentIngestionWorkflow.get_status)

        return status_result

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow not found: {e}",
        )


@router.get(
    "/health",
    summary="Ingestion service health check",
    description="Check if the ingestion service is running",
)
async def health_check() -> dict[str, str]:
    """Health check for ingestion service"""
    from ...version import __version__

    return {
        "status": "healthy",
        "service": "ingestion",
        "version": __version__,
    }
