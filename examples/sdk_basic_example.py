"""Minimal example of using the VectorDB SDK.

This is a simplified example showing the most common operations.
"""

import asyncio
import random
from vectordb_sdk import VectorDBClient


async def main():
    """Quick start example."""

    async with VectorDBClient(base_url="http://localhost:8000") as client:
        # Create library with unique name
        library = await client.create_library(
            name=f"quickstart-{random.randint(1000, 9999)}",
            description="Quick start example",
            vector_dimension=384,
        )
        print(f"Created library: {library['name']}")

        # Create document
        document = await client.create_document(
            library_id=library["library_id"],
            title="Sample Document",
            content="This is a sample document for testing the SDK.",
        )
        print(f"Created document: {document['title']}")

        # Create chunk with embedding
        random.seed(42)
        vector = [random.random() for _ in range(384)]

        chunk = await client.create_chunk(
            document_id=document["document_id"],
            content="This is a sample chunk.",
            vector=vector,
        )
        print(f"Created chunk: {chunk['chunk_id'][:20]}...")

        # NOTE: Search functionality not yet implemented in backend (Phase 5)
        # Uncomment when search endpoint is available:
        # query_vector = [random.random() for _ in range(384)]
        # results = await client.search(
        #     library_id=library["library_id"],
        #     query_vector=query_vector,
        #     k=5,
        # )
        # print(f"\nSearch found {results['total']} results:")
        # for result in results["results"]:
        #     print(f"  - Score: {result['score']:.4f}, Content: {result['content'][:50]}...")

        # Cleanup
        await client.delete_library(library["library_id"])
        print("\nCleaned up successfully!")


if __name__ == "__main__":
    asyncio.run(main())
