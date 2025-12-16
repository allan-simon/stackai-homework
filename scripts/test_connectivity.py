"""Test httpx connectivity from inside Docker container.

This script helps diagnose if httpx hangs when making requests to other nodes.
Run this inside a container:
    docker cp scripts/test_connectivity.py vectordb-node-1:/tmp/
    docker exec vectordb-node-1 python /tmp/test_connectivity.py
"""

import asyncio
import time

import httpx


async def test_httpx():
    print("Testing httpx connectivity...")
    start = time.time()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            print(f"Client created after {time.time()-start:.3f}s")
            print("Calling POST...")
            response = await client.post(
                "http://node-2:8000/raft/request_vote",
                json={
                    "term": 1,
                    "candidate_id": "test",
                    "last_log_index": 0,
                    "last_log_term": 0,
                },
            )
            print(f"Got response after {time.time()-start:.3f}s: {response.status_code}")
            print(f"Response body: {response.json()}")
    except Exception as e:
        print(f"ERROR after {time.time()-start:.3f}s: {type(e).__name__}: {e}")


if __name__ == "__main__":
    asyncio.run(test_httpx())
