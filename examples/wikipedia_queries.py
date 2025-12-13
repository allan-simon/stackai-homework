#!/usr/bin/env python3
"""
Example Wikipedia queries demonstrating semantic search capabilities.

This script shows how to perform semantic searches over indexed Wikipedia articles,
demonstrating the power of vector-based similarity search.
"""

import argparse
import json
import sys
from typing import List, Dict, Any

try:
    import requests
except ImportError:
    print("Error: requests library not found. Install with: pip install requests")
    sys.exit(1)

# Configuration
COHERE_API_URL = "https://api.cohere.ai/v1/embed"

# Example queries that showcase different topics
EXAMPLE_QUERIES = [
    {
        "query": "quantum mechanics principles",
        "description": "Physics - quantum theory and wave functions"
    },
    {
        "query": "Renaissance art techniques and perspective",
        "description": "Art history - Italian Renaissance and artistic innovations"
    },
    {
        "query": "machine learning neural networks",
        "description": "Computer Science - AI and deep learning"
    },
    {
        "query": "ancient Roman Empire history",
        "description": "History - classical civilization"
    },
    {
        "query": "DNA and genetic code",
        "description": "Biology - molecular genetics"
    },
    {
        "query": "French Revolution causes and consequences",
        "description": "History - 18th century Europe"
    },
    {
        "query": "existentialism and human consciousness",
        "description": "Philosophy - 20th century thought"
    },
    {
        "query": "black holes and gravitational physics",
        "description": "Astrophysics - general relativity"
    },
    {
        "query": "Shakespeare plays and literary themes",
        "description": "Literature - English Renaissance drama"
    },
    {
        "query": "climate change and global warming",
        "description": "Environmental science - contemporary issues"
    }
]


class WikipediaSearcher:
    """Search indexed Wikipedia articles."""

    def __init__(self, api_url: str, cohere_key: str):
        """
        Initialize the searcher.

        Args:
            api_url: Vector DB API URL
            cohere_key: Cohere API key
        """
        self.api_url = api_url.rstrip("/")
        self.cohere_key = cohere_key
        self.session = requests.Session()

    def generate_embedding(self, text: str) -> List[float]:
        """
        Generate embedding for search query.

        Args:
            text: Query text

        Returns:
            Embedding vector
        """
        url = COHERE_API_URL
        headers = {
            "Authorization": f"Bearer {self.cohere_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "texts": [text],
            "model": "embed-english-v3.0",
            "input_type": "search_query",
            "embedding_types": ["float"]
        }

        try:
            response = self.session.post(url, json=payload, headers=headers)
            response.raise_for_status()
            return response.json()["embeddings"]["float"][0]
        except requests.RequestException as e:
            print(f"Error generating embedding: {e}")
            raise

    def search(
        self,
        library_id: str,
        query_text: str,
        k: int = 5,
        filters: Dict[str, Any] = None
    ) -> List[Dict[str, Any]]:
        """
        Search for similar chunks.

        Args:
            library_id: Library ID
            query_text: Search query
            k: Number of results
            filters: Optional metadata filters

        Returns:
            List of search results
        """
        # Generate query embedding
        query_vector = self.generate_embedding(query_text)

        # Search endpoint
        url = f"{self.api_url}/api/v1/libraries/{library_id}/search"

        payload = {
            "query_vector": query_vector,
            "k": k
        }

        if filters:
            payload["filters"] = filters

        try:
            response = self.session.post(url, json=payload)
            response.raise_for_status()
            return response.json()["results"]
        except requests.RequestException as e:
            print(f"Error performing search: {e}")
            if hasattr(e.response, 'text'):
                print(f"Response: {e.response.text}")
            raise

    def get_libraries(self) -> List[Dict[str, Any]]:
        """Get list of libraries."""
        url = f"{self.api_url}/api/v1/libraries"

        try:
            response = self.session.get(url)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            print(f"Error fetching libraries: {e}")
            raise

    def display_results(
        self,
        query: str,
        results: List[Dict[str, Any]],
        show_content: bool = False
    ):
        """
        Display search results in a readable format.

        Args:
            query: Search query
            results: Search results
            show_content: Show chunk content
        """
        print(f"\n{'=' * 80}")
        print(f"Query: {query}")
        print(f"{'=' * 80}\n")

        if not results:
            print("No results found.\n")
            return

        for i, result in enumerate(results, 1):
            chunk = result.get("chunk", {})
            score = result.get("score", 0)

            metadata = chunk.get("metadata", {})
            document_title = metadata.get("document_title", "Unknown")
            chunk_index = metadata.get("chunk_index", 0)

            print(f"{i}. {document_title} (chunk {chunk_index})")
            print(f"   Score: {score:.4f}")

            if show_content:
                content = chunk.get("content", "")
                # Show first 200 chars
                preview = content[:200] + "..." if len(content) > 200 else content
                print(f"   Content: {preview}")

            print()


def run_example_queries(
    searcher: WikipediaSearcher,
    library_id: str,
    interactive: bool = False
):
    """
    Run example queries.

    Args:
        searcher: WikipediaSearcher instance
        library_id: Library ID to search
        interactive: Pause between queries
    """
    print("\n" + "=" * 80)
    print("WIKIPEDIA SEMANTIC SEARCH EXAMPLES")
    print("=" * 80)

    for i, example in enumerate(EXAMPLE_QUERIES, 1):
        query = example["query"]
        description = example["description"]

        print(f"\n[{i}/{len(EXAMPLE_QUERIES)}] {description}")
        print(f"Query: \"{query}\"")

        try:
            results = searcher.search(library_id, query, k=5)
            searcher.display_results(query, results, show_content=False)

            if interactive:
                input("Press Enter to continue...")

        except Exception as e:
            print(f"Error: {e}\n")
            continue


def interactive_search(searcher: WikipediaSearcher, library_id: str):
    """
    Interactive search mode.

    Args:
        searcher: WikipediaSearcher instance
        library_id: Library ID to search
    """
    print("\n" + "=" * 80)
    print("INTERACTIVE SEARCH MODE")
    print("=" * 80)
    print("\nType your queries (or 'quit' to exit, 'examples' to see examples)")
    print()

    while True:
        try:
            query = input("Search> ").strip()

            if not query:
                continue

            if query.lower() in ["quit", "exit", "q"]:
                print("Goodbye!")
                break

            if query.lower() == "examples":
                print("\nExample queries:")
                for i, example in enumerate(EXAMPLE_QUERIES, 1):
                    print(f"  {i}. {example['query']}")
                    print(f"     ({example['description']})")
                print()
                continue

            # Perform search
            results = searcher.search(library_id, query, k=5)
            searcher.display_results(query, results, show_content=True)

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except Exception as e:
            print(f"Error: {e}\n")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Search Wikipedia articles with semantic queries"
    )
    parser.add_argument(
        "--api-url",
        default="http://localhost:8000",
        help="Vector DB API URL (default: http://localhost:8000)"
    )
    parser.add_argument(
        "--cohere-key",
        help="Cohere API key (or set COHERE_API_KEY env var)"
    )
    parser.add_argument(
        "--library-id",
        help="Library ID to search (if not specified, will list libraries)"
    )
    parser.add_argument(
        "--library-name",
        default="Wikipedia",
        help="Library name to search (default: Wikipedia)"
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Interactive search mode"
    )
    parser.add_argument(
        "--query",
        help="Single query to run"
    )
    parser.add_argument(
        "-k",
        type=int,
        default=5,
        help="Number of results (default: 5)"
    )

    args = parser.parse_args()

    # Get Cohere API key
    import os
    cohere_key = args.cohere_key or os.environ.get("COHERE_API_KEY")
    if not cohere_key:
        parser.error("Cohere API key required (--cohere-key or COHERE_API_KEY env var)")

    # Create searcher
    searcher = WikipediaSearcher(
        api_url=args.api_url,
        cohere_key=cohere_key
    )

    # Get library ID
    library_id = args.library_id

    if not library_id:
        # List libraries and find by name
        print("Fetching libraries...")
        libraries = searcher.get_libraries()

        if not libraries:
            print("No libraries found. Index some Wikipedia articles first.")
            sys.exit(1)

        print(f"\nFound {len(libraries)} libraries:")
        for lib in libraries:
            print(f"  - {lib['name']} (ID: {lib['library_id']})")
            print(f"    Documents: {lib.get('document_count', 0)}, "
                  f"Chunks: {lib.get('chunk_count', 0)}")

        # Find library by name
        matching = [lib for lib in libraries if args.library_name in lib['name']]

        if matching:
            library_id = matching[0]['library_id']
            print(f"\nUsing library: {matching[0]['name']} ({library_id})")
        else:
            print(f"\nNo library matching '{args.library_name}' found.")
            print("Specify --library-id or --library-name")
            sys.exit(1)

    # Run queries
    if args.query:
        # Single query
        results = searcher.search(library_id, args.query, k=args.k)
        searcher.display_results(args.query, results, show_content=True)
    elif args.interactive:
        # Interactive mode
        interactive_search(searcher, library_id)
    else:
        # Example queries
        run_example_queries(searcher, library_id, interactive=False)


if __name__ == "__main__":
    main()
