"""Chaos testing infrastructure and fixtures.

Provides utilities for fault injection, service disruption, and chaos testing.
"""

import asyncio
from typing import Callable
from unittest.mock import AsyncMock, patch

import httpx
import pytest


# =============================================================================
# Fault Injection Fixtures
# =============================================================================


@pytest.fixture
def inject_network_partition():
    """Fixture to simulate network partitions between Raft nodes.

    Usage:
        with inject_network_partition(["node-1"], ["node-2", "node-3"]):
            # node-1 cannot communicate with node-2 and node-3
            ...
    """

    def _partition(isolated_nodes: list[str], majority_nodes: list[str]):
        """Create a network partition.

        Args:
            isolated_nodes: List of node IDs to isolate
            majority_nodes: List of node IDs in the majority partition
        """

        async def failing_rpc(*args, **kwargs):
            """Simulate network failure."""
            raise httpx.ConnectError("Network unreachable (simulated partition)")

        # Return a context manager that patches the RPC client
        return patch(
            "vectordb.clustering.raft_rpc.RaftRPCClient.send_request", side_effect=failing_rpc
        )

    return _partition


@pytest.fixture
def inject_cohere_api_failure():
    """Fixture to simulate Cohere API failures.

    Usage:
        with inject_cohere_api_failure(failure_type="timeout"):
            # Cohere API calls will timeout
            ...
    """

    def _inject(
        failure_type: str = "timeout",
        failure_count: int = -1,  # -1 = infinite failures
        delay_seconds: float = 0.0,
    ):
        """Inject Cohere API failures.

        Args:
            failure_type: Type of failure ("timeout", "503", "429", "500")
            failure_count: Number of failures before success (-1 for infinite)
            delay_seconds: Delay before raising error
        """
        call_count = {"count": 0}

        async def failing_api(*args, **kwargs):
            """Simulate API failure."""
            call_count["count"] += 1

            # Add delay if specified
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

            # Return success after failure_count failures
            if failure_count > 0 and call_count["count"] > failure_count:
                return {"embeddings": [[0.1, 0.2, 0.3]]}

            # Raise appropriate error
            if failure_type == "timeout":
                raise httpx.TimeoutException("Request timed out (simulated)")
            elif failure_type == "503":
                response = AsyncMock()
                response.status_code = 503
                raise httpx.HTTPStatusError(
                    "503 Service Unavailable (simulated)", request=AsyncMock(), response=response
                )
            elif failure_type == "429":
                response = AsyncMock()
                response.status_code = 429
                raise httpx.HTTPStatusError(
                    "429 Too Many Requests (simulated)", request=AsyncMock(), response=response
                )
            elif failure_type == "500":
                response = AsyncMock()
                response.status_code = 500
                raise httpx.HTTPStatusError(
                    "500 Internal Server Error (simulated)", request=AsyncMock(), response=response
                )
            else:
                raise ValueError(f"Unknown failure type: {failure_type}")

        return patch("httpx.AsyncClient.post", side_effect=failing_api)

    return _inject


@pytest.fixture
def inject_temporal_failure():
    """Fixture to simulate Temporal server failures.

    Usage:
        with inject_temporal_failure(duration=5.0):
            # Temporal is down for 5 seconds
            ...
    """

    def _inject(duration: float = 5.0, failure_type: str = "connection"):
        """Inject Temporal failure.

        Args:
            duration: How long the failure lasts (seconds)
            failure_type: Type of failure ("connection", "timeout")
        """

        async def failing_temporal(*args, **kwargs):
            """Simulate Temporal failure."""
            await asyncio.sleep(duration)

            if failure_type == "connection":
                from temporalio.service import RPCError

                raise RPCError(
                    "Connection refused (simulated)",
                    status=None,
                    message="Temporal server unavailable",
                )
            elif failure_type == "timeout":
                raise asyncio.TimeoutError("Temporal operation timed out")
            else:
                raise ValueError(f"Unknown failure type: {failure_type}")

        return patch("temporalio.client.Client.start_workflow", side_effect=failing_temporal)

    return _inject


# =============================================================================
# Service Management Utilities
# =============================================================================


class ChaosClusterManager:
    """Helper class for chaos operations on RaftTestCluster.

    Extends RaftTestCluster with chaos testing capabilities like:
    - Killing nodes
    - Creating network partitions
    - Simulating crashes
    """

    def __init__(self, cluster):
        """Initialize with a RaftTestCluster instance.

        Args:
            cluster: RaftTestCluster instance
        """
        self.cluster = cluster
        self._partitions = {}  # node_id -> set of blocked node_ids

    async def kill_node(self, node_id: str):
        """Simulate node crash by stopping it.

        Args:
            node_id: ID of node to kill
        """
        node = self.cluster.get_node(node_id)
        await node.stop()

    async def restart_node(self, node_id: str):
        """Restart a killed node.

        Args:
            node_id: ID of node to restart
        """
        node = self.cluster.get_node(node_id)
        await node.start()

    def create_partition(self, isolated_nodes: list[str], majority_nodes: list[str]):
        """Create a network partition.

        Args:
            isolated_nodes: Nodes isolated from majority
            majority_nodes: Nodes in the majority partition
        """
        # Track partitions
        for node_id in isolated_nodes:
            self._partitions[node_id] = set(majority_nodes)
        for node_id in majority_nodes:
            if node_id not in self._partitions:
                self._partitions[node_id] = set()
            self._partitions[node_id].update(isolated_nodes)

    def heal_partition(self):
        """Heal all network partitions."""
        self._partitions.clear()

    def is_partitioned(self, source: str, target: str) -> bool:
        """Check if communication between nodes is partitioned.

        Args:
            source: Source node ID
            target: Target node ID

        Returns:
            True if partitioned, False otherwise
        """
        return target in self._partitions.get(source, set())


@pytest.fixture
def chaos_manager():
    """Fixture providing ChaosClusterManager.

    Usage:
        async with RaftTestCluster(3) as cluster:
            chaos = chaos_manager(cluster)
            await chaos.kill_node("node-1")
            ...
    """

    def _create(cluster):
        return ChaosClusterManager(cluster)

    return _create


# =============================================================================
# Event-Based Waiting Utilities (for reliable chaos tests)
# =============================================================================


async def wait_for_condition(
    check_fn: Callable,
    timeout: float = 5.0,
    poll_interval: float = 0.05,
    error_msg: str = "Condition not met",
) -> bool:
    """Wait for a condition to become true.

    Args:
        check_fn: Async function that returns True when condition is met
        timeout: Maximum time to wait in seconds
        poll_interval: How often to check condition in seconds
        error_msg: Error message if timeout occurs

    Returns:
        True if condition met

    Raises:
        TimeoutError: If condition not met within timeout
    """
    import time

    start_time = time.time()

    while time.time() - start_time < timeout:
        if await check_fn():
            return True
        await asyncio.sleep(poll_interval)

    raise TimeoutError(f"{error_msg} (waited {timeout}s)")


@pytest.fixture
def wait_for():
    """Fixture providing wait_for_condition utility."""
    return wait_for_condition
