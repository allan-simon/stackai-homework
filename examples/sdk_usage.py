"""Example usage of the VectorDB Python SDK.

This script demonstrates all major SDK operations:
- Creating and managing libraries
- Creating documents and chunks
- Performing vector similarity search
- Error handling

Run this script after starting the VectorDB server:
    python examples/sdk_usage.py
"""

import asyncio
from vectordb_sdk import VectorDBClient, VectorDBError


async def main():
    """Demonstrate VectorDB SDK usage."""

    # Initialize client
    async with VectorDBClient(base_url="http://localhost:8000") as client:
        try:
            print("=" * 80)
            print("VectorDB SDK Example Usage")
            print("=" * 80)

            # ================================================================
            # Step 1: Create a library
            # ================================================================
            print("\n[1] Creating a library...")
            library = await client.create_library(
                name="example-library",
                description="Example library for SDK demonstration",
                vector_dimension=384,  # Cohere embed-english-light-v3.0
                index_type="flat",
                metadata={
                    "embedding_model": "embed-english-light-v3.0",
                    "provider": "cohere",
                    "created_by": "sdk_example",
                },
            )
            print(f"✓ Created library: {library['library_id']}")
            print(f"  Name: {library['name']}")
            print(f"  Dimension: {library['vector_dimension']}")
            print(f"  Index: {library['index_type']}")

            library_id = library["library_id"]

            # ================================================================
            # Step 2: List all libraries
            # ================================================================
            print("\n[2] Listing all libraries...")
            libraries = await client.list_libraries()
            print(f"✓ Found {len(libraries)} library(ies)")
            for lib in libraries:
                print(f"  - {lib['name']} ({lib['library_id']})")

            # ================================================================
            # Step 3: Create a document
            # ================================================================
            print("\n[3] Creating a document...")
            document = await client.create_document(
                library_id=library_id,
                title="Introduction to Vector Databases",
                content=(
                    "Vector databases are specialized databases designed to store and query "
                    "high-dimensional vectors efficiently. They enable semantic search, "
                    "recommendation systems, and many AI applications."
                ),
                metadata={
                    "author": "SDK Example",
                    "category": "tutorial",
                    "language": "en",
                },
            )
            print(f"✓ Created document: {document['document_id']}")
            print(f"  Title: {document['title']}")

            document_id = document["document_id"]

            # ================================================================
            # Step 4: Create chunks with embeddings
            # ================================================================
            print("\n[4] Creating chunks...")

            # In a real application, you would generate embeddings using Cohere API
            # For this example, we'll use dummy vectors
            import random

            random.seed(42)

            chunks_data = [
                {
                    "content": "Vector databases are specialized databases designed to store vectors.",
                    "metadata": {"chunk_index": 0, "section": "introduction"},
                },
                {
                    "content": "They enable semantic search and recommendation systems.",
                    "metadata": {"chunk_index": 1, "section": "use_cases"},
                },
                {
                    "content": "Vector databases use indexing algorithms for efficient similarity search.",
                    "metadata": {"chunk_index": 2, "section": "algorithms"},
                },
            ]

            chunk_ids = []
            for chunk_data in chunks_data:
                # Generate random vector (in real usage, call Cohere API here)
                vector = [random.random() for _ in range(384)]

                chunk = await client.create_chunk(
                    document_id=document_id,
                    content=chunk_data["content"],
                    vector=vector,
                    metadata=chunk_data["metadata"],
                )
                chunk_ids.append(chunk["chunk_id"])
                print(
                    f"✓ Created chunk {chunk_data['metadata']['chunk_index']}: {chunk['chunk_id'][:20]}..."
                )

            # ================================================================
            # Step 5: Search for similar vectors (NOT YET IMPLEMENTED)
            # ================================================================
            # NOTE: Search functionality not yet implemented in backend (Phase 5)
            # Uncomment when search endpoint is available:
            #
            # print("\n[5] Performing similarity search...")
            # query_vector = [random.random() for _ in range(384)]
            # search_results = await client.search(
            #     library_id=library_id,
            #     query_vector=query_vector,
            #     k=3,
            #     filters={},
            #     include_vectors=False,
            # )
            # print(f"✓ Found {search_results['total']} result(s)")
            # print(f"  Query dimension: {search_results['query_dimension']}")
            # print("\nTop results:")
            # for i, result in enumerate(search_results["results"], 1):
            #     print(f"\n  [{i}] Score: {result['score']:.4f}")
            #     print(f"      Content: {result['content'][:60]}...")
            #     print(f"      Chunk ID: {result['chunk_id'][:20]}...")
            #     print(f"      Metadata: {result['metadata']}")

            # ================================================================
            # Step 5: Update library metadata
            # ================================================================
            print("\n[5] Updating library...")
            updated_library = await client.update_library(
                library_id=library_id,
                description="Updated description - SDK example completed",
                metadata={
                    "embedding_model": "embed-english-light-v3.0",
                    "provider": "cohere",
                    "created_by": "sdk_example",
                    "updated": True,
                },
            )
            print(f"✓ Updated library: {updated_library['name']}")
            print(f"  New description: {updated_library['description']}")

            # ================================================================
            # Step 6: Retrieve specific resources
            # ================================================================
            print("\n[6] Retrieving specific resources...")

            # Get library
            fetched_library = await client.get_library(library_id)
            print(f"✓ Retrieved library: {fetched_library['name']}")

            # Get document
            fetched_document = await client.get_document(document_id)
            print(f"✓ Retrieved document: {fetched_document['title']}")
            print(f"  Chunks: {len(fetched_document['chunk_ids'])}")

            # Get chunk
            fetched_chunk = await client.get_chunk(chunk_ids[0])
            print(f"✓ Retrieved chunk: {fetched_chunk['chunk_id'][:20]}...")
            print(f"  Content: {fetched_chunk['content'][:60]}...")

            # ================================================================
            # Step 7: List resources
            # ================================================================
            print("\n[7] Listing resources...")

            documents = await client.list_documents(library_id)
            print(f"✓ Documents in library: {len(documents)}")

            chunks = await client.list_chunks(document_id)
            print(f"✓ Chunks in document: {len(chunks)}")

            # ================================================================
            # Step 8: Cleanup - Delete resources
            # ================================================================
            print("\n[8] Cleaning up resources...")

            # Delete individual chunks (optional - cascade delete will handle this)
            # for chunk_id in chunk_ids:
            #     await client.delete_chunk(chunk_id)
            #     print(f"✓ Deleted chunk: {chunk_id[:20]}...")

            # Delete document (cascade deletes chunks)
            await client.delete_document(document_id)
            print("✓ Deleted document and its chunks")

            # Delete library (cascade deletes all documents and chunks)
            await client.delete_library(library_id)
            print("✓ Deleted library and all associated data")

            print("\n" + "=" * 80)
            print("SDK Example Completed Successfully!")
            print("=" * 80)

        except VectorDBError as e:
            print(f"\n❌ VectorDB Error: {e.message}")
            if e.status_code:
                print(f"   Status Code: {e.status_code}")
        except Exception as e:
            print(f"\n❌ Unexpected Error: {e}")
            raise


if __name__ == "__main__":
    asyncio.run(main())
