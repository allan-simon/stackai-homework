"""Test if concurrent httpx requests cause hangs.

This simulates the election scenario where multiple nodes send RPCs simultaneously.
"""

import asyncio
import time

import httpx


async def send_request(node_id: int, target: str):
    """Send a single request (simulating one node sending RequestVote)."""
    print(f"[Node {node_id}] Starting request to {target}")
    start = time.time()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.post(
                f"http://{target}:8000/raft/request_vote",
                json={
                    "term": 1,
                    "candidate_id": f"node-{node_id}",
                    "last_log_index": 0,
                    "last_log_term": 0,
                },
            )
            duration = time.time() - start
            print(
                f"[Node {node_id}] SUCCESS after {duration:.3f}s: "
                f"{response.status_code} - {response.json()}"
            )
            return True
    except Exception as e:
        duration = time.time() - start
        print(f"[Node {node_id}] ERROR after {duration:.3f}s: {type(e).__name__}: {e}")
        return False


async def test_concurrent():
    """Simulate 3 nodes all sending RPCs simultaneously (like election)."""
    print("=" * 60)
    print("Testing concurrent httpx requests (simulating elections)")
    print("=" * 60)

    # Simulate: node-1 → node-2, node-2 → node-3, node-3 → node-1
    tasks = [
        send_request(1, "node-2"),
        send_request(2, "node-3"),
        send_request(3, "node-1"),
    ]

    # Run all concurrently (like elections do)
    results = await asyncio.gather(*tasks, return_exceptions=True)

    print("\n" + "=" * 60)
    print(f"Completed: {sum(1 for r in results if r is True)}/3 succeeded")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(test_concurrent())
