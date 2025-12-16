"""Integration tests for index failure during ingestion.

This test suite verifies Bug #1: Index update failures are silently ignored
during chunk ingestion, leading to data inconsistency (chunk in DB but not in index).
"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import LogEntry
from vectordb.clustering.raft_state_machine import RaftStateMachine

# Import test utilities
sys.path.insert(0, str(Path(__file__).parent.parent / "test_utils"))
from raft_test_repos import (
    InMemoryChunkRepository,
    InMemoryDocumentRepository,
    InMemoryLibraryRepository,
)


@pytest.fixture
def single_node_config():
    """Create configuration for a single-node cluster."""
    nodes = [RaftNodeConfig(node_id="node-1", host="localhost", port=9001)]
    return RaftClusterConfig(node_id="node-1", nodes=nodes)


@pytest.fixture
def mock_index_manager():
    """Create a mock IndexManager that can simulate failures."""
    manager = MagicMock()

    # Default: Create a mock index that works normally
    mock_index = MagicMock()
    mock_index.insert = MagicMock()

    # get_index returns the mock index
    manager.get_index = AsyncMock(return_value=mock_index)

    return manager


class TestIndexUpdateFailure:
    """Test that index update failures during ingestion are handled correctly."""

    async def test_index_failure_silently_ignored(self, single_node_config, mock_index_manager):
        """Test Bug #1: Index update failure is silently ignored.

        This test demonstrates the critical bug where a chunk is created in SQLite
        but NOT added to the vector index if the index update fails. The operation
        appears successful even though the data is unsearchable.

        Expected (buggy) behavior:
        - Chunk is created in chunk_repo
        - Index update fails
        - Error is logged but swallowed
        - State machine application succeeds
        - Result: Chunk in DB but NOT in index (DATA INCONSISTENCY)
        """
        # Setup
        node = RaftNode(single_node_config)
        await node.start()

        chunk_repo = InMemoryChunkRepository()
        document_repo = InMemoryDocumentRepository()
        library_repo = InMemoryLibraryRepository()

        # Create a mock document first
        from vectordb.domain.models.document import Document
        from datetime import UTC, datetime

        doc = Document(
            document_id="doc-1",
            library_id="lib-1",
            title="Test Doc",
            content="Test content",
            metadata={},
            chunk_ids=[],
            created_at=datetime.now(UTC),
        )
        await document_repo.create(doc)

        # Configure mock index manager to FAIL on insert
        mock_index = MagicMock()
        mock_index.insert = MagicMock(side_effect=Exception("Index insert failed!"))
        mock_index_manager.get_index = AsyncMock(return_value=mock_index)

        # Create state machine with failing index
        state_machine = RaftStateMachine(
            chunk_repo=chunk_repo,
            document_repo=document_repo,
            library_repo=library_repo,
            index_manager=mock_index_manager,
        )

        # Set state machine callback
        applied_entries = []

        async def callback(entry: LogEntry):
            await state_machine.apply_log_entry(entry)
            applied_entries.append(entry)

        node.set_state_machine_callback(callback)

        try:
            # Make node the leader
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Append a create_chunk entry
            chunk_command = {
                "chunk_id": "chunk-1",
                "document_id": "doc-1",
                "content": "Test chunk content",
                "vector": [0.1, 0.2, 0.3],
                "library_id": "lib-1",
                "start_offset": 0,
                "end_offset": 10,
                "metadata": {},
                "created_at": datetime.now(UTC).isoformat(),
            }

            await node.append_entry(command=chunk_command, command_type="create_chunk")

            # Simulate majority replication (single node, so immediate)
            await node._update_commit_index()

            # Wait for application
            await asyncio.sleep(0.1)

            # EXPECTED BEHAVIOR (what we want after the fix):
            # The index update should either:
            # 1. Succeed after retries, OR
            # 2. Fail in a visible way (logged as CRITICAL)

            # 1. Entry should be applied
            assert len(applied_entries) == 1
            assert node.volatile.last_applied == 1

            # 2. Chunk should exist in repository
            chunk = await chunk_repo.get_by_id("chunk-1")
            assert chunk is not None

            # 3. Index insert was attempted
            mock_index.insert.assert_called_with("chunk-1", [0.1, 0.2, 0.3])

            # 4. BUG: The index insert was called ONLY ONCE (no retries!)
            # EXPECTED: Should retry multiple times before giving up
            # This test will FAIL until we add retry logic
            assert mock_index.insert.call_count > 1, (
                "Index insert should be retried on failure, but was only called once! "
                "This is Bug #1: No retry mechanism for index failures."
            )

        finally:
            await node.stop()

    async def test_index_failure_creates_inconsistent_state(
        self, single_node_config, mock_index_manager
    ):
        """Test that index failure leads to inconsistent state across DB and index.

        This test shows that after an index failure:
        - Chunk is in SQLite (can be retrieved via chunk_repo.get_by_id)
        - Chunk is NOT in index (search queries won't find it)
        - No mechanism exists to detect or repair this inconsistency
        """
        node = RaftNode(single_node_config)
        await node.start()

        chunk_repo = InMemoryChunkRepository()
        document_repo = InMemoryDocumentRepository()
        library_repo = InMemoryLibraryRepository()

        # Create document
        from vectordb.domain.models.document import Document
        from datetime import UTC, datetime

        doc = Document(
            document_id="doc-1",
            library_id="lib-1",
            title="Test Doc",
            content="",
            metadata={},
            chunk_ids=[],
            created_at=datetime.now(UTC),
        )
        await document_repo.create(doc)

        # Track what gets inserted into the index
        inserted_chunks = []
        attempt_counts = {}

        def track_insert(chunk_id, vector):
            # Track attempts
            attempt_counts[chunk_id] = attempt_counts.get(chunk_id, 0) + 1

            # Simulate transient failure: chunk-2 fails on first attempt, succeeds on retry
            if chunk_id == "chunk-2" and attempt_counts[chunk_id] == 1:
                raise Exception("Index failure for chunk-2 (transient)")

            inserted_chunks.append(chunk_id)

        mock_index = MagicMock()
        mock_index.insert = MagicMock(side_effect=track_insert)
        mock_index_manager.get_index = AsyncMock(return_value=mock_index)

        state_machine = RaftStateMachine(
            chunk_repo=chunk_repo,
            document_repo=document_repo,
            library_repo=library_repo,
            index_manager=mock_index_manager,
        )

        async def callback(entry: LogEntry):
            await state_machine.apply_log_entry(entry)

        node.set_state_machine_callback(callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            # Ingest 3 chunks, one will fail
            for i in range(1, 4):
                chunk_command = {
                    "chunk_id": f"chunk-{i}",
                    "document_id": "doc-1",
                    "content": f"Content {i}",
                    "vector": [0.1 * i, 0.2 * i, 0.3 * i],
                    "library_id": "lib-1",
                    "start_offset": 0,
                    "end_offset": 10,
                    "metadata": {},
                    "created_at": datetime.now(UTC).isoformat(),
                }
                await node.append_entry(command=chunk_command, command_type="create_chunk")

            await node._update_commit_index()
            await asyncio.sleep(0.2)

            # Verify: All 3 chunks are in the repository
            for i in range(1, 4):
                chunk = await chunk_repo.get_by_id(f"chunk-{i}")
                assert chunk is not None, f"Chunk {i} should exist in DB"

            # EXPECTED: All chunks should be in the index after retries
            # Even if chunk-2 failed initially, it should be retried
            # This test will FAIL until we add retry logic
            assert "chunk-1" in inserted_chunks
            assert "chunk-2" in inserted_chunks, (
                "Chunk-2 should be in index after retries! "
                "Bug #1: Index failures are not retried, causing data inconsistency."
            )
            assert "chunk-3" in inserted_chunks

        finally:
            await node.stop()

    async def test_index_manager_none_works_correctly(self, single_node_config):
        """Test that ingestion works correctly when index_manager is None.

        This is the single-node/non-indexed mode.
        """
        node = RaftNode(single_node_config)
        await node.start()

        chunk_repo = InMemoryChunkRepository()
        document_repo = InMemoryDocumentRepository()
        library_repo = InMemoryLibraryRepository()

        # Create document
        from vectordb.domain.models.document import Document
        from datetime import UTC, datetime

        doc = Document(
            document_id="doc-1",
            library_id="lib-1",
            title="Test Doc",
            content="",
            metadata={},
            chunk_ids=[],
            created_at=datetime.now(UTC),
        )
        await document_repo.create(doc)

        # State machine with NO index manager
        state_machine = RaftStateMachine(
            chunk_repo=chunk_repo,
            document_repo=document_repo,
            library_repo=library_repo,
            index_manager=None,  # No index
        )

        applied_entries = []

        async def callback(entry: LogEntry):
            await state_machine.apply_log_entry(entry)
            applied_entries.append(entry)

        node.set_state_machine_callback(callback)

        try:
            await node._become_follower(1)
            await node._become_candidate()
            await node._become_leader()

            chunk_command = {
                "chunk_id": "chunk-1",
                "document_id": "doc-1",
                "content": "Test content",
                "vector": [0.1, 0.2, 0.3],
                "library_id": "lib-1",
                "start_offset": 0,
                "end_offset": 10,
                "metadata": {},
                "created_at": datetime.now(UTC).isoformat(),
            }

            await node.append_entry(command=chunk_command, command_type="create_chunk")
            await node._update_commit_index()
            await asyncio.sleep(0.1)

            # Verify: Chunk created successfully
            assert len(applied_entries) == 1
            chunk = await chunk_repo.get_by_id("chunk-1")
            assert chunk is not None

        finally:
            await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
