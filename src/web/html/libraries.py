"""
HTML fragment endpoints for library management
Returns formatted HTML for HTMX consumption
"""

from fastapi import APIRouter, Form
from fastapi.responses import HTMLResponse

from ..client import get_vectordb_client

router = APIRouter()


@router.get("/libraries", response_class=HTMLResponse)
async def list_libraries_html() -> str:
    """
    Return list of libraries as HTML fragment.

    This endpoint fetches libraries using the VectorDB SDK and returns
    formatted HTML for HTMX to display.
    """
    client = get_vectordb_client()

    try:
        async with client:
            libraries = await client.list_libraries()

        if not libraries:
            return """
            <x-empty-state class="block text-center py-8 text-gray-500">
                <p class="mb-4">No libraries yet. Create your first library to get started!</p>
            </x-empty-state>
            """

        # Build library cards HTML
        library_cards = []
        for lib in libraries:
            library_cards.append(
                f"""
            <x-library-card class="block bg-white rounded-lg border border-gray-200 hover:border-blue-500 transition">
                <a href="/web/static/documents.html?library_id={lib['library_id']}&library_name={lib['name']}" class="block p-6">
                    <x-library-header class="block flex items-start justify-between mb-3">
                        <div>
                            <h3 class="text-lg font-semibold text-gray-900 hover:text-blue-600">{lib['name']}</h3>
                            <p class="text-sm text-gray-500 mt-1">{lib.get('description', 'No description')}</p>
                        </div>
                    </x-library-header>
                    <x-library-meta class="block text-sm text-gray-600">
                        <span class="font-medium">Documents:</span> {lib.get('document_count', 0)}
                        <span class="ml-4 font-medium">Dimension:</span> {lib.get('vector_dimension', 'N/A')}
                        <span class="ml-4 font-medium">Index:</span> {lib.get('index_type', 'flat')}
                    </x-library-meta>
                </a>
                <x-library-actions class="block px-6 pb-4 pt-2 border-t border-gray-100">
                    <button
                        hx-delete="/web/html/libraries/{lib['library_id']}"
                        hx-confirm="Are you sure you want to delete '{lib['name']}'?"
                        hx-target="#libraries-container"
                        hx-swap="innerHTML"
                        class="text-red-600 hover:text-red-800 text-sm font-medium"
                        onclick="event.stopPropagation()"
                    >
                        Delete
                    </button>
                </x-library-actions>
            </x-library-card>
            """
            )

        return f"""
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            {''.join(library_cards)}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p>Error loading libraries: {str(e)}</p>
        </x-error-state>
        """


@router.post("/libraries", response_class=HTMLResponse)
async def create_library_html(
    name: str = Form(...),
    description: str = Form(""),
    vector_dimension: int = 1024,  # Default to match Cohere embed-english-v3.0
    index_type: str = Form("flat"),
) -> str:
    """
    Create a new library and return updated library list.

    This endpoint uses the VectorDB SDK to create a library, then returns
    the updated library list as HTML.
    """
    client = get_vectordb_client()

    try:
        async with client:
            # Create library via SDK
            await client.create_library(
                name=name,
                description=description,
                vector_dimension=vector_dimension,
                index_type=index_type,
            )

            # Return updated list
            libraries = await client.list_libraries()

        # Return success message + updated list
        if not libraries:
            return """
            <x-empty-state class="block text-center py-8 text-gray-500">
                <p class="mb-4">No libraries yet.</p>
            </x-empty-state>
            """

        # Build library cards
        library_cards = []
        for lib in libraries:
            library_cards.append(
                f"""
            <x-library-card class="block bg-white rounded-lg border border-gray-200 hover:border-blue-500 transition">
                <a href="/web/static/documents.html?library_id={lib['library_id']}&library_name={lib['name']}" class="block p-6">
                    <x-library-header class="block flex items-start justify-between mb-3">
                        <div>
                            <h3 class="text-lg font-semibold text-gray-900 hover:text-blue-600">{lib['name']}</h3>
                            <p class="text-sm text-gray-500 mt-1">{lib.get('description', 'No description')}</p>
                        </div>
                    </x-library-header>
                    <x-library-meta class="block text-sm text-gray-600">
                        <span class="font-medium">Documents:</span> {lib.get('document_count', 0)}
                        <span class="ml-4 font-medium">Dimension:</span> {lib.get('vector_dimension', 'N/A')}
                        <span class="ml-4 font-medium">Index:</span> {lib.get('index_type', 'flat')}
                    </x-library-meta>
                </a>
                <x-library-actions class="block px-6 pb-4 pt-2 border-t border-gray-100">
                    <button
                        hx-delete="/web/html/libraries/{lib['library_id']}"
                        hx-confirm="Are you sure you want to delete '{lib['name']}'?"
                        hx-target="#libraries-container"
                        hx-swap="innerHTML"
                        class="text-red-600 hover:text-red-800 text-sm font-medium"
                        onclick="event.stopPropagation()"
                    >
                        Delete
                    </button>
                </x-library-actions>
            </x-library-card>
            """
            )

        return f"""
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            {''.join(library_cards)}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p>Error creating library: {str(e)}</p>
        </x-error-state>
        """


@router.delete("/libraries/{library_id}", response_class=HTMLResponse)
async def delete_library_html(library_id: str) -> str:
    """
    Delete a library and return updated library list.

    This endpoint uses the VectorDB SDK to delete a library, then returns
    the updated library list as HTML.
    """
    client = get_vectordb_client()

    try:
        async with client:
            # Delete library via SDK
            await client.delete_library(library_id)

            # Return updated list
            libraries = await client.list_libraries()

        if not libraries:
            return """
            <x-empty-state class="block text-center py-8 text-gray-500">
                <p class="mb-4">No libraries remaining. Create a new library to get started!</p>
            </x-empty-state>
            """

        # Build library cards
        library_cards = []
        for lib in libraries:
            library_cards.append(
                f"""
            <x-library-card class="block bg-white rounded-lg border border-gray-200 hover:border-blue-500 transition">
                <a href="/web/static/documents.html?library_id={lib['library_id']}&library_name={lib['name']}" class="block p-6">
                    <x-library-header class="block flex items-start justify-between mb-3">
                        <div>
                            <h3 class="text-lg font-semibold text-gray-900 hover:text-blue-600">{lib['name']}</h3>
                            <p class="text-sm text-gray-500 mt-1">{lib.get('description', 'No description')}</p>
                        </div>
                    </x-library-header>
                    <x-library-meta class="block text-sm text-gray-600">
                        <span class="font-medium">Documents:</span> {lib.get('document_count', 0)}
                        <span class="ml-4 font-medium">Dimension:</span> {lib.get('vector_dimension', 'N/A')}
                        <span class="ml-4 font-medium">Index:</span> {lib.get('index_type', 'flat')}
                    </x-library-meta>
                </a>
                <x-library-actions class="block px-6 pb-4 pt-2 border-t border-gray-100">
                    <button
                        hx-delete="/web/html/libraries/{lib['library_id']}"
                        hx-confirm="Are you sure you want to delete '{lib['name']}'?"
                        hx-target="#libraries-container"
                        hx-swap="innerHTML"
                        class="text-red-600 hover:text-red-800 text-sm font-medium"
                        onclick="event.stopPropagation()"
                    >
                        Delete
                    </button>
                </x-library-actions>
            </x-library-card>
            """
            )

        return f"""
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            {''.join(library_cards)}
        </div>
        """

    except Exception as e:
        return f"""
        <x-error-state class="block text-center py-8 text-red-600">
            <p>Error deleting library: {str(e)}</p>
        </x-error-state>
        """
