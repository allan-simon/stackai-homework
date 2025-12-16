"""
HTML fragment endpoints for document upload
Returns formatted HTML for HTMX consumption
"""

import os
import tempfile
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import HTMLResponse
from temporalio.client import Client

from ..client import get_vectordb_client

router = APIRouter()


async def get_temporal_client() -> Client:
    """
    Get Temporal client.

    Returns:
        Temporal client instance
    """
    temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
    try:
        client = await Client.connect(temporal_host)
        return client
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Temporal server not available: {e}",
        )


@router.get("/library-select", response_class=HTMLResponse)
async def get_library_select_html() -> str:
    """
    Return library selection dropdown as HTML fragment.

    This endpoint fetches libraries and returns a dropdown select element.
    """
    client = get_vectordb_client()

    try:
        async with client:
            libraries = await client.list_libraries()

        if not libraries:
            return """
            <x-no-libraries class="block bg-yellow-50 border border-yellow-200 rounded-lg p-4" data-test-id="no-libraries">
                <p class="text-yellow-800 text-sm font-medium">No libraries available</p>
                <p class="text-yellow-600 text-xs mt-1">
                    Please <a href="/web/static/libraries.html" class="underline hover:text-yellow-800">create a library</a> first before uploading documents.
                </p>
            </x-no-libraries>
            """

        # Build options
        options = ['<option value="">Select a library...</option>']
        for lib in libraries:
            options.append(
                f'<option value="{lib["library_id"]}">'
                f'{lib["name"]} (dim: {lib.get("vector_dimension", "N/A")}, index: {lib.get("index_type", "flat")})'
                f"</option>"
            )

        return f"""
        <select
            id="library-select"
            data-test-id="library-select"
            class="w-full px-3 py-2 border border-gray-300 rounded-md focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            onchange="document.getElementById('selected-library-id').value = this.value; updateUploadButton();"
        >
            {''.join(options)}
        </select>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-red-600 text-sm" data-test-id="library-select-error">
            <p>Error loading libraries: {str(e)}</p>
        </x-error-state>
        """


@router.post("/upload", response_class=HTMLResponse)
async def upload_file_html(
    library_id: str = Form(...),
    file: UploadFile = File(...),
) -> str:
    """
    Handle file upload and return status tracking HTML.

    This endpoint:
    1. Validates the file is a ZIP
    2. Saves it temporarily
    3. Calls the ingestion API to start the workflow
    4. Returns HTML with progress tracking via HTMX polling

    Args:
        library_id: Library to upload to
        file: ZIP file upload

    Returns:
        HTML fragment with workflow status and progress tracking
    """
    # Validate file type
    if not file.filename or not file.filename.endswith(".zip"):
        return """
        <x-error-state class="block bg-red-50 border border-red-200 rounded-lg p-6 text-center mt-4" data-test-id="upload-error-invalid-file">
            <p class="text-red-600 font-semibold">Invalid File Type</p>
            <p class="text-sm text-red-500 mt-2">Only ZIP files are supported</p>
        </x-error-state>
        """

    try:
        # Save file temporarily
        upload_dir = Path(tempfile.gettempdir()) / "web_uploads"
        upload_dir.mkdir(exist_ok=True)

        file_id = str(uuid.uuid4())
        temp_file_path = upload_dir / f"{file_id}.zip"

        contents = await file.read()
        with open(temp_file_path, "wb") as f:
            f.write(contents)

        # Call ingestion API
        ingestion_url = os.getenv("INGESTION_API_URL", "http://localhost:8000/ingest/api/v1")

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            with open(temp_file_path, "rb") as f:
                files = {"file": (file.filename, f, "application/zip")}
                data = {"library_id": library_id}

                response = await http_client.post(
                    f"{ingestion_url}/upload",
                    files=files,
                    data=data,
                )

            if response.status_code != 202:
                return f"""
                <x-error-state class="block bg-red-50 border border-red-200 rounded-lg p-6 text-center mt-4" data-test-id="upload-error-api-failure">
                    <p class="text-red-600 font-semibold">Upload Failed</p>
                    <p class="text-sm text-red-500 mt-2">Server returned: {response.status_code}</p>
                    <p class="text-xs text-red-400 mt-1">{response.text}</p>
                </x-error-state>
                """

            result = response.json()
            workflow_id = result["workflow_id"]

        # Clean up temp file
        temp_file_path.unlink()

        # Return success with progress tracking
        return f"""
        <x-upload-success class="block bg-white rounded-lg shadow p-6 mt-4" data-test-id="upload-success">
            <x-success-header class="block text-center mb-6">
                <div class="inline-flex items-center justify-center w-16 h-16 bg-green-100 rounded-full mb-4">
                    <svg class="w-8 h-8 text-green-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path>
                    </svg>
                </div>
                <h3 class="text-lg font-semibold text-gray-900">Upload Started</h3>
                <p class="text-sm text-gray-600 mt-1" data-test-id="upload-filename">File: {file.filename}</p>
                <p class="text-xs text-gray-500" data-test-id="upload-workflow-id" data-workflow-id="{workflow_id}">Workflow ID: {workflow_id}</p>
            </x-success-header>

            <!-- Progress Container with HTMX Polling -->
            <div
                id="progress-container"
                data-test-id="progress-container"
                hx-get="/web/html/upload-status/{workflow_id}"
                hx-trigger="load, every 2s"
                hx-swap="innerHTML"
            >
                <x-loading class="block text-center py-4 text-gray-500">
                    <svg class="animate-spin h-8 w-8 mx-auto mb-2 text-blue-600" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                        <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                    Initializing workflow...
                </x-loading>
            </div>
        </x-upload-success>
        """

    except Exception as e:
        # Clean up on error
        if temp_file_path.exists():
            temp_file_path.unlink()

        return f"""
        <x-error-state class="block bg-red-50 border border-red-200 rounded-lg p-6 text-center mt-4" data-test-id="upload-error-exception">
            <p class="text-red-600 font-semibold">Upload Failed</p>
            <p class="text-sm text-red-500 mt-2">{str(e)}</p>
        </x-error-state>
        """


@router.get("/upload-status/{workflow_id}", response_class=HTMLResponse)
async def get_upload_status_html(workflow_id: str) -> str:
    """
    Get workflow status and return progress HTML.

    This endpoint polls the ingestion API for workflow status and
    returns formatted HTML showing progress.

    Args:
        workflow_id: Workflow ID to track

    Returns:
        HTML fragment with current progress
    """
    try:
        # Query ingestion API for status
        ingestion_url = os.getenv("INGESTION_API_URL", "http://localhost:8000/ingest/api/v1")

        async with httpx.AsyncClient(timeout=10.0) as http_client:
            response = await http_client.get(f"{ingestion_url}/status/{workflow_id}")

            if response.status_code != 200:
                return """
                <x-error class="block text-center py-4 text-red-600" data-test-id="status-error-api">
                    <p class="font-semibold">Failed to fetch status</p>
                </x-error>
                """

            status_data = response.json()

        # Extract status information
        status = status_data.get("status", "unknown")
        current_step = status_data.get("current_step", "unknown")
        progress = status_data.get("progress", 0)
        files_processed = status_data.get("files_processed", 0)
        chunks_created = status_data.get("chunks_created", 0)
        embeddings_created = status_data.get("embeddings_created", 0)
        chunks_indexed = status_data.get("chunks_indexed", 0)
        errors = status_data.get("errors", [])
        total_errors = status_data.get("total_errors", 0)

        # Map steps to user-friendly names
        step_names = {
            "starting": "Initializing",
            "unzipping": "Extracting files",
            "detecting_content": "Detecting content types",
            "chunking": "Chunking documents",
            "generating_embeddings": "Generating embeddings",
            "indexing": "Indexing into database",
            "done": "Complete",
        }
        step_display = step_names.get(current_step, current_step)

        # Determine status color
        if status == "completed":
            status_color = "green"
        elif status == "failed":
            status_color = "red"
        elif status == "running":
            status_color = "blue"
        else:
            status_color = "gray"

        # Build progress bar
        progress_bar = f"""
        <div class="w-full bg-gray-200 rounded-full h-3 mb-4">
            <div
                class="bg-{status_color}-600 h-3 rounded-full transition-all duration-500"
                style="width: {progress}%"
                data-test-id="progress-bar"
                data-progress="{progress}"
            ></div>
        </div>
        <p class="text-center text-sm text-gray-600 mb-6" data-test-id="progress-text">
            <span class="font-semibold text-{status_color}-600">{progress}%</span> - {step_display}
        </p>
        """

        # Build stats grid
        stats = f"""
        <div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6" data-test-id="stats-grid">
            <div class="bg-blue-50 rounded-lg p-4 text-center" data-test-id="stat-files">
                <p class="text-2xl font-bold text-blue-600" data-value="{files_processed}">{files_processed}</p>
                <p class="text-xs text-gray-600 mt-1">Files Processed</p>
            </div>
            <div class="bg-green-50 rounded-lg p-4 text-center" data-test-id="stat-chunks">
                <p class="text-2xl font-bold text-green-600" data-value="{chunks_created}">{chunks_created}</p>
                <p class="text-xs text-gray-600 mt-1">Chunks Created</p>
            </div>
            <div class="bg-purple-50 rounded-lg p-4 text-center" data-test-id="stat-embeddings">
                <p class="text-2xl font-bold text-purple-600" data-value="{embeddings_created}">{embeddings_created}</p>
                <p class="text-xs text-gray-600 mt-1">Embeddings</p>
            </div>
            <div class="bg-indigo-50 rounded-lg p-4 text-center" data-test-id="stat-indexed">
                <p class="text-2xl font-bold text-indigo-600" data-value="{chunks_indexed}">{chunks_indexed}</p>
                <p class="text-xs text-gray-600 mt-1">Indexed</p>
            </div>
        </div>
        """

        # Build error display if any
        error_html = ""
        if total_errors > 0:
            error_list = "\n".join([f"<li class='text-xs'>{error}</li>" for error in errors[:5]])
            error_html = f"""
            <div class="bg-yellow-50 border border-yellow-200 rounded-lg p-4 mb-4" data-test-id="error-display" data-error-count="{total_errors}">
                <p class="text-sm font-semibold text-yellow-800">⚠️ {total_errors} Error(s) Occurred</p>
                <ul class="list-disc list-inside text-yellow-700 mt-2">
                    {error_list}
                </ul>
                {f'<p class="text-xs text-yellow-600 mt-2">... and {total_errors - 5} more</p>' if total_errors > 5 else ''}
            </div>
            """

        # Determine if we should stop polling
        stop_polling = 'hx-trigger="none"' if status in ["completed", "failed"] else ""

        # Build final status message
        if status == "completed":
            final_message = """
            <div class="bg-green-50 border border-green-200 rounded-lg p-4 text-center" data-test-id="status-complete">
                <p class="text-green-800 font-semibold">🎉 Processing Complete!</p>
                <p class="text-sm text-green-600 mt-1">Your documents have been successfully indexed.</p>
                <a href="/web/static/libraries.html" class="inline-block mt-3 text-sm text-green-700 underline hover:text-green-900">
                    View Libraries →
                </a>
            </div>
            """
        elif status == "failed":
            final_message = """
            <div class="bg-red-50 border border-red-200 rounded-lg p-4 text-center" data-test-id="status-failed">
                <p class="text-red-800 font-semibold">❌ Processing Failed</p>
                <p class="text-sm text-red-600 mt-1">The workflow encountered errors. Please check the logs.</p>
            </div>
            """
        else:
            final_message = """
            <div class="text-center text-gray-600" data-test-id="status-running">
                <p class="text-sm">Processing in progress...</p>
            </div>
            """

        return f"""
        <div {stop_polling}>
            {progress_bar}
            {stats}
            {error_html}
            {final_message}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error class="block text-center py-4 text-red-600" data-test-id="status-error-exception">
            <p class="font-semibold">Status Check Failed</p>
            <p class="text-sm mt-2">{str(e)}</p>
        </x-error>
        """
