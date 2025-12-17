"""
HTML fragment endpoints for document viewing and search
Returns formatted HTML for HTMX consumption
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from ..client import get_vectordb_client

router = APIRouter()


class SearchResultsRequest(BaseModel):
    """Request body for rendering search results."""

    results: list[dict[str, Any]]
    query: str


class TextSearchRequest(BaseModel):
    """Request body for text search."""

    library_id: str
    query_text: str
    k: int = 10
    filters: dict[str, Any] | None = None
    include_vectors: bool = False


@router.get("/documents", response_class=HTMLResponse)
async def list_documents_html(library_id: str = Query(...)) -> str:
    """
    Return list of documents for a library as HTML fragment.

    Args:
        library_id: Library ID from query parameter

    Returns:
        HTML fragment with document cards
    """
    client = get_vectordb_client()

    try:
        async with client:
            documents = await client.list_documents(library_id)

        if not documents:
            return """
            <x-empty-state class="block text-center py-12 text-gray-500">
                <svg class="w-16 h-16 mx-auto mb-4 text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                <p class="text-lg font-medium mb-2">No documents yet</p>
                <p class="text-sm">Upload documents to get started</p>
            </x-empty-state>
            """

        # Build document cards HTML
        document_cards = []
        for doc in documents:
            # Truncate content for preview
            content = doc.get("content", "")
            content_preview = content[:200] + "..." if len(content) > 200 else content

            # Format metadata
            metadata = doc.get("metadata", {})
            metadata_items = []
            for key, value in metadata.items():
                if key in ["author", "source_type", "language", "word_count"]:
                    metadata_items.append(
                        f"<span class='mr-3'><span class='font-medium'>{key}:</span> {value}</span>"
                    )

            metadata_html = (
                " ".join(metadata_items)
                if metadata_items
                else "<span class='text-gray-400'>No metadata</span>"
            )

            # Format created_at
            created_at = doc.get("created_at", "Unknown")
            if isinstance(created_at, str) and "T" in created_at:
                created_at = created_at.split("T")[0]

            chunk_count = len(doc.get("chunk_ids", []))

            document_cards.append(
                f"""
            <x-document-card class="block p-6 bg-white rounded-lg border border-gray-200 hover:border-blue-400 transition mb-4">
                <x-document-header class="block mb-3">
                    <h4 class="text-lg font-semibold text-gray-900 mb-2">{doc.get('title', 'Untitled')}</h4>
                    <x-document-meta class="block text-xs text-gray-500 space-y-1">
                        <div>
                            <span class="font-medium">Created:</span> {created_at}
                            <span class="ml-4 font-medium">Chunks:</span> {chunk_count}
                        </div>
                        <div>
                            <span class="font-medium">ID:</span> <code class="bg-gray-100 px-1 py-0.5 rounded">{doc.get('document_id', 'N/A')}</code>
                        </div>
                    </x-document-meta>
                </x-document-header>
                <x-document-content class="block mb-3">
                    <p class="text-sm text-gray-700 leading-relaxed">{content_preview}</p>
                </x-document-content>
                <x-document-metadata class="block text-xs text-gray-600 border-t border-gray-100 pt-3">
                    {metadata_html}
                </x-document-metadata>
                <x-document-actions class="block mt-4 pt-3 border-t border-gray-100">
                    <button
                        hx-delete="/web/html/documents/{doc.get('document_id')}"
                        hx-confirm="Are you sure you want to delete this document?"
                        hx-target="#content-container"
                        hx-vals='{{"library_id": "{library_id}"}}'
                        class="text-red-600 hover:text-red-800 text-sm font-medium"
                    >
                        Delete
                    </button>
                </x-document-actions>
            </x-document-card>
            """
            )

        return f"""
        <div class="space-y-4">
            <script>
                document.getElementById('content-count').textContent = '{len(documents)} documents';
            </script>
            {''.join(document_cards)}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p class="font-semibold">Error loading documents</p>
            <p class="text-sm mt-2">{str(e)}</p>
        </x-error-state>
        """


@router.post("/search", response_class=JSONResponse)
async def search_library(request: TextSearchRequest) -> dict[str, Any]:
    """
    Perform text-based search using the SDK.

    Args:
        request: Text search request with library_id, query_text, k, filters

    Returns:
        JSON response with search results
    """
    client = get_vectordb_client()

    try:
        async with client:
            results = await client.search_text(
                library_id=request.library_id,
                query_text=request.query_text,
                k=request.k,
                filters=request.filters or {},
                include_vectors=request.include_vectors,
            )
        return results
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Search failed: {str(e)}",
        )


@router.post("/search-results", response_class=HTMLResponse)
async def render_search_results(request: SearchResultsRequest) -> str:
    """
    Render search results as HTML fragment.

    Args:
        request: Search results and query

    Returns:
        HTML fragment with search result cards
    """
    results = request.results

    if not results:
        return """
        <x-empty-state class="block text-center py-12 text-gray-500">
            <svg class="w-16 h-16 mx-auto mb-4 text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            <p class="text-lg font-medium mb-2">No results found</p>
            <p class="text-sm">Try a different search query</p>
        </x-empty-state>
        """

    # Group results by document
    documents_map: dict[str, dict[str, Any]] = {}
    for result in results:
        doc_id = result.get("document_id")
        if not doc_id:
            continue
        if doc_id not in documents_map:
            documents_map[doc_id] = {
                "document_id": doc_id,
                "chunks": [],
            }
        documents_map[doc_id]["chunks"].append(result)

    # Build search result cards
    result_cards = []
    for doc_id, doc_data in documents_map.items():
        chunks = doc_data["chunks"]

        # Get the best matching chunk (highest score)
        best_chunk = max(chunks, key=lambda x: x.get("score", 0))
        score = best_chunk.get("score", 0)

        chunk_cards = []
        for chunk in chunks[:3]:  # Show top 3 chunks per document
            chunk_content = chunk.get("content", "")
            chunk_score = chunk.get("score", 0)

            chunk_cards.append(
                f"""
                <div class="p-3 bg-gray-50 rounded border border-gray-200 mb-2">
                    <div class="flex items-start justify-between mb-2">
                        <span class="text-xs font-medium text-gray-600">Chunk ID: {chunk.get('chunk_id', 'N/A')}</span>
                        <span class="text-xs font-semibold text-blue-600">Score: {chunk_score:.4f}</span>
                    </div>
                    <p class="text-sm text-gray-700 leading-relaxed">{chunk_content}</p>
                </div>
                """
            )

        if len(chunks) > 3:
            chunk_cards.append(
                f'<p class="text-xs text-gray-500 text-center">+ {len(chunks) - 3} more chunks</p>'
            )

        result_cards.append(
            f"""
        <x-search-result-card class="block p-6 bg-white rounded-lg border-2 border-blue-200 hover:border-blue-400 transition mb-4">
            <x-result-header class="block flex items-start justify-between mb-4">
                <div>
                    <h4 class="text-lg font-semibold text-gray-900 mb-1">Document: {doc_id}</h4>
                    <p class="text-sm text-gray-600">{len(chunks)} matching chunks</p>
                </div>
                <div class="text-right">
                    <span class="inline-block px-3 py-1 bg-blue-100 text-blue-800 text-sm font-semibold rounded-full">
                        Best: {score:.4f}
                    </span>
                </div>
            </x-result-header>
            <x-result-chunks class="block">
                {''.join(chunk_cards)}
            </x-result-chunks>
        </x-search-result-card>
        """
        )

    return f"""
    <div class="space-y-4">
        {''.join(result_cards)}
    </div>
    """


@router.delete("/documents/{document_id}", response_class=HTMLResponse)
async def delete_document_html(document_id: str, library_id: str = Query(...)) -> str:
    """
    Delete a document and return updated document list.

    Args:
        document_id: Document ID to delete
        library_id: Library ID from query parameter

    Returns:
        HTML fragment with updated document list
    """
    client = get_vectordb_client()

    try:
        async with client:
            # Delete document via SDK
            await client.delete_document(document_id)

            # Return updated list
            documents = await client.list_documents(library_id)

        if not documents:
            return """
            <x-empty-state class="block text-center py-12 text-gray-500">
                <svg class="w-16 h-16 mx-auto mb-4 text-gray-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                <p class="text-lg font-medium mb-2">No documents remaining</p>
                <p class="text-sm">Upload documents to get started</p>
            </x-empty-state>
            """

        # Build document cards HTML (reuse same logic as list_documents_html)
        document_cards = []
        for doc in documents:
            content = doc.get("content", "")
            content_preview = content[:200] + "..." if len(content) > 200 else content

            metadata = doc.get("metadata", {})
            metadata_items = []
            for key, value in metadata.items():
                if key in ["author", "source_type", "language", "word_count"]:
                    metadata_items.append(
                        f"<span class='mr-3'><span class='font-medium'>{key}:</span> {value}</span>"
                    )

            metadata_html = (
                " ".join(metadata_items)
                if metadata_items
                else "<span class='text-gray-400'>No metadata</span>"
            )

            created_at = doc.get("created_at", "Unknown")
            if isinstance(created_at, str) and "T" in created_at:
                created_at = created_at.split("T")[0]

            chunk_count = len(doc.get("chunk_ids", []))

            document_cards.append(
                f"""
            <x-document-card class="block p-6 bg-white rounded-lg border border-gray-200 hover:border-blue-400 transition mb-4">
                <x-document-header class="block mb-3">
                    <h4 class="text-lg font-semibold text-gray-900 mb-2">{doc.get('title', 'Untitled')}</h4>
                    <x-document-meta class="block text-xs text-gray-500 space-y-1">
                        <div>
                            <span class="font-medium">Created:</span> {created_at}
                            <span class="ml-4 font-medium">Chunks:</span> {chunk_count}
                        </div>
                        <div>
                            <span class="font-medium">ID:</span> <code class="bg-gray-100 px-1 py-0.5 rounded">{doc.get('document_id', 'N/A')}</code>
                        </div>
                    </x-document-meta>
                </x-document-header>
                <x-document-content class="block mb-3">
                    <p class="text-sm text-gray-700 leading-relaxed">{content_preview}</p>
                </x-document-content>
                <x-document-metadata class="block text-xs text-gray-600 border-t border-gray-100 pt-3">
                    {metadata_html}
                </x-document-metadata>
                <x-document-actions class="block mt-4 pt-3 border-t border-gray-100">
                    <button
                        hx-delete="/web/html/documents/{doc.get('document_id')}"
                        hx-confirm="Are you sure you want to delete this document?"
                        hx-target="#content-container"
                        hx-vals='{{"library_id": "{library_id}"}}'
                        class="text-red-600 hover:text-red-800 text-sm font-medium"
                    >
                        Delete
                    </button>
                </x-document-actions>
            </x-document-card>
            """
            )

        return f"""
        <div class="space-y-4">
            <script>
                document.getElementById('content-count').textContent = '{len(documents)} documents';
            </script>
            {''.join(document_cards)}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p class="font-semibold">Error deleting document</p>
            <p class="text-sm mt-2">{str(e)}</p>
        </x-error-state>
        """
