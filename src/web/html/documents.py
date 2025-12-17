"""
HTML fragment endpoints for document viewing and search
Returns formatted HTML for HTMX consumption
"""

import html
from datetime import datetime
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


class AskRequest(BaseModel):
    """Request body for RAG question answering."""

    library_id: str
    query_text: str
    k: int = 5
    filters: dict[str, Any] | None = None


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
    Groups results by document and includes matching chunk excerpts.

    Args:
        request: Text search request with library_id, query_text, k, filters

    Returns:
        JSON response with document-level search results
    """
    client = get_vectordb_client()

    try:
        async with client:
            # Get chunk-level search results
            chunk_results = await client.search_text(
                library_id=request.library_id,
                query_text=request.query_text,
                k=request.k,
                filters=request.filters or {},
                include_vectors=False,
            )

            # Group chunks by document_id
            doc_chunks_map: dict[str, list[dict[str, Any]]] = {}
            for chunk in chunk_results.get("results", []):
                doc_id = chunk.get("document_id")
                if doc_id:
                    if doc_id not in doc_chunks_map:
                        doc_chunks_map[doc_id] = []
                    doc_chunks_map[doc_id].append(chunk)

            # Fetch document details and build results
            document_results = []
            for doc_id, chunks in doc_chunks_map.items():
                try:
                    # Get document details
                    document = await client.get_document(doc_id)

                    # Find best matching chunk
                    best_chunk = max(chunks, key=lambda c: c.get("score", 0))

                    # Build document result with excerpt
                    document_results.append(
                        {
                            "document_id": doc_id,
                            "title": document.get("title", "Untitled"),
                            "content": document.get("content", ""),
                            "metadata": document.get("metadata", {}),
                            "created_at": document.get("created_at"),
                            "chunk_count": len(document.get("chunk_ids", [])),
                            "matching_chunks": len(chunks),
                            "best_score": best_chunk.get("score", 0),
                            "excerpt": best_chunk.get("content", ""),
                            "excerpt_chunk_id": best_chunk.get("chunk_id"),
                        }
                    )
                except Exception:
                    # Skip documents that can't be fetched
                    continue

            # Sort by best score
            document_results.sort(key=lambda d: d["best_score"], reverse=True)

            return {
                "results": document_results,
                "total": len(document_results),
                "query_text": request.query_text,
            }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Search failed: {str(e)}",
        )


@router.post("/ask", response_class=JSONResponse)
async def ask_question(request: AskRequest) -> dict[str, Any]:
    """
    Perform RAG (Retrieval-Augmented Generation) query using Temporal workflow.
    This generates an AI answer to the question using document context.

    Args:
        request: Ask request with library_id, query_text, k, filters

    Returns:
        JSON response with generated answer and sources
    """
    client = get_vectordb_client()

    try:
        async with client:
            # Call RAG endpoint which uses Temporal workflow with re-ranking
            result = await client.rag_query(
                library_id=request.library_id,
                query_text=request.query_text,
                k=request.k,
                filters=request.filters or {},
            )

            return {
                "answer": result.get("answer", ""),
                "sources": result.get("sources", []),
                "query_text": result.get("query_text", request.query_text),
                "library_id": result.get("library_id", request.library_id),
                "workflow_id": result.get("workflow_id", ""),
                "total_sources": result.get("total_sources", 0),
            }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"RAG query failed: {str(e)}",
        )


@router.post("/search-results", response_class=HTMLResponse)
async def render_search_results(request: SearchResultsRequest) -> str:
    """
    Render search results as HTML fragment.
    Results are now document-level with excerpts.

    Args:
        request: Search results and query

    Returns:
        HTML fragment with document result cards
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

    # Build document result cards
    result_cards = []
    for doc in results:
        doc_id = html.escape(doc.get("document_id", "N/A"))
        title = html.escape(doc.get("title", "Untitled"))
        excerpt = html.escape(doc.get("excerpt", ""))
        content = html.escape(doc.get("content", ""))
        best_score = doc.get("best_score", 0)
        matching_chunks = doc.get("matching_chunks", 0)
        chunk_count = doc.get("chunk_count", 0)
        metadata = doc.get("metadata", {})
        created_at = doc.get("created_at", "")

        # Format created_at
        if created_at and "T" in created_at:
            created_at = created_at.split("T")[0]

        # Format metadata (escape keys and values)
        metadata_items = []

        # Display all metadata fields with nice formatting
        for key, value in metadata.items():
            escaped_key = html.escape(str(key))

            # Format values nicely
            if key == "size":
                # Convert bytes to KB
                size_kb = value / 1024 if isinstance(value, (int, float)) else value
                escaped_value = (
                    f"{size_kb:.1f} KB"
                    if isinstance(size_kb, (int, float))
                    else html.escape(str(value))
                )
            elif key == "modification_time":
                # Format Unix timestamp as date
                try:
                    dt = datetime.fromtimestamp(value)
                    escaped_value = dt.strftime("%Y-%m-%d")
                except (ValueError, TypeError, OSError):
                    escaped_value = html.escape(str(value))
            else:
                escaped_value = html.escape(str(value))

            metadata_items.append(
                f'<span class="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-gray-100 text-gray-700 mr-2">{escaped_key}: {escaped_value}</span>'
            )

        metadata_html = "".join(metadata_items) if metadata_items else ""

        # Create unique ID for this document card
        card_id = f"doc-{doc_id}"

        result_cards.append(
            f"""
        <x-document-result-card class="block p-6 bg-white rounded-lg border-2 border-blue-200 hover:border-blue-400 transition mb-4" id="{card_id}">
            <x-result-header class="block mb-4">
                <div class="flex items-start justify-between mb-2">
                    <div class="flex-1">
                        <h4 class="text-xl font-semibold text-gray-900 mb-1">{title}</h4>
                        <div class="flex items-center gap-3 text-xs text-gray-500">
                            <span>📄 {chunk_count} chunks</span>
                            <span>✨ {matching_chunks} matches</span>
                            {f'<span>📅 {created_at}</span>' if created_at else ''}
                        </div>
                    </div>
                    <div class="text-right">
                        <span class="inline-block px-3 py-1 bg-blue-100 text-blue-800 text-sm font-semibold rounded-full">
                            {(best_score * 100):.1f}% match
                        </span>
                    </div>
                </div>
                <div class="text-xs text-gray-500 font-mono bg-gray-50 px-2 py-1 rounded">
                    ID: {doc_id}
                </div>
            </x-result-header>
            <x-result-excerpt class="block mb-3">
                <div class="bg-blue-50 border-l-4 border-blue-400 p-4 rounded">
                    <p class="text-xs text-blue-600 font-medium mb-2">📌 Best matching excerpt:</p>
                    <pre class="text-sm text-gray-800 leading-relaxed italic whitespace-pre-wrap font-sans">"{excerpt}"</pre>
                </div>
            </x-result-excerpt>
            {f'<x-result-metadata class="block mb-3 flex flex-wrap gap-2">{metadata_html}</x-result-metadata>' if metadata_html else ''}
            <x-result-actions class="block">
                <button
                    onclick="toggleContent('{card_id}')"
                    class="text-blue-600 hover:text-blue-800 text-sm font-medium"
                >
                    📖 View full document
                </button>
            </x-result-actions>
            <x-result-full-content class="hidden mt-4 pt-4 border-t border-gray-200" id="{card_id}-content">
                <pre class="text-sm text-gray-700 leading-relaxed whitespace-pre-wrap font-sans">{content}</pre>
            </x-result-full-content>
        </x-document-result-card>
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
