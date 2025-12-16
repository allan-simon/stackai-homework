"""Integration tests for leader failure during ingestion.

This test suite verifies Bug #2: When the leader dies during ingestion,
the client gets a timeout error and there's no automatic retry mechanism.
"""

import asyncio
import sys
from pathlib import Path

import pytest

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import LogEntry
from vectordb.clustering.raft_write_coordinator import RaftWriteCoordinator
from vectordb.clustering.raft_state_machine import RaftStateMachine

# Import test utilities
sys.path.insert(0, str(Path(__file__).parent.parent / "test_utils"))
from raft_test_repos import (
    InMemoryChunkRepository,
    InMemoryDocumentRepository,
    InMemoryLibraryRepository,
)


@pytest.fixture
def three_node_cluster():
    """Create configuration for a 3-node cluster."""
    nodes = [
        RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
        RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
        RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
    ]
    return [
        RaftClusterConfig(node_id="node-1", nodes=nodes),
        RaftClusterConfig(node_id="node-2", nodes=nodes),
        RaftClusterConfig(node_id="node-3", nodes=nodes),
    ]


class TestLeaderFailureDuringIngestion:
    """Test leader failure scenarios during chunk ingestion."""

    async def test_leader_dies_before_replication(self, three_node_cluster):
        """Test: Leader dies immediately after append_entry but before replication.

        Scenario:
        1. Client sends create_chunk request to leader
        2. Leader appends to local log (index=1)
        3. Leader DIES before sending AppendEntries to followers
        4. Entry is only on the dead leader's log
        5. Client gets timeout waiting for commit

        Expected behavior:
        - Entry never replicated to majority
        - Entry is NOT committed
        - New leader won't have this entry
        - Client gets TimeoutError
        - Data is SAFE (chunk not created anywhere)
        """
        nodes = [RaftNode(config) for config in three_node_cluster]
        for node in nodes:
            await node.start()

        # Track applied entries
        applied = {node.node_id: [] for node in nodes}

        async def make_callback(node_id):
            async def callback(entry: LogEntry):
                applied[node_id].append(entry)

            return callback

        for node in nodes:
            node.set_state_machine_callback(await make_callback(node.node_id))

        try:
            # Setup: node-1 is leader
            leader = nodes[0]
            await leader._become_follower(1)
            await leader._become_candidate()
            await leader._become_leader()

            for follower in nodes[1:]:
                await follower._become_follower(2)

            # Create write coordinator
            coordinator = RaftWriteCoordinator(leader, commit_timeout_seconds=1.0)

            # Append entry to leader's log
            chunk_command = {
                "chunk_id": "chunk-1",
                "document_id": "doc-1",
                "content": "Test content",
                "vector": [0.1, 0.2, 0.3],
                "library_id": "lib-1",
            }

            # Start write operation (this will append to log)
            write_task = asyncio.create_task(
                coordinator.write(command_type="create_chunk", command=chunk_command)
            )

            # Give it time to append to leader's log
            await asyncio.sleep(0.05)

            # Verify entry is in leader's log
            assert len(leader.persistent.log) == 1
            assert leader.persistent.log[0].command["chunk_id"] == "chunk-1"

            # LEADER DIES (simulate by stopping it)
            # Note: We don't start replication, so followers never get the entry
            await leader.stop()

            # Wait for write operation to timeout
            with pytest.raises(TimeoutError):
                await write_task

            # Verify: Followers don't have the entry
            for follower in nodes[1:]:
                assert len(follower.persistent.log) == 0

            # Verify: No chunks were created (entry never committed)
            for node_id, entries in applied.items():
                assert len(entries) == 0, f"Node {node_id} should not have applied any entries"

            # Data is SAFE: Entry was lost, but no inconsistency

        finally:
            for node in nodes:
                if node != leader:  # leader already stopped
                    await node.stop()

    async def test_leader_dies_during_replication(self, three_node_cluster):
        """Test: Leader dies DURING replication to followers.

        Scenario:
        1. Leader appends entry to log
        2. Leader sends AppendEntries to follower-1 (SUCCESS)
        3. Leader DIES before sending to follower-2
        4. Entry is on 2 nodes (leader + follower-1) but not committed yet
        5. New leader election happens

        Expected behavior:
        - If follower-1 becomes new leader: Entry survives, gets committed
        - If follower-2 becomes new leader: Entry is lost (didn't have it)
        - Data consistency preserved either way
        """
        nodes = [RaftNode(config) for config in three_node_cluster]
        for node in nodes:
            await node.start()

        applied = {node.node_id: [] for node in nodes}

        async def make_callback(node_id):
            async def callback(entry: LogEntry):
                applied[node_id].append(entry)

            return callback

        for node in nodes:
            node.set_state_machine_callback(await make_callback(node.node_id))

        try:
            # Setup: node-1 is leader
            leader = nodes[0]
            await leader._become_follower(1)
            await leader._become_candidate()
            await leader._become_leader()

            followers = nodes[1:]
            for follower in followers:
                await follower._become_follower(2)

            coordinator = RaftWriteCoordinator(leader, commit_timeout_seconds=1.0)

            # Append entry
            chunk_command = {
                "chunk_id": "chunk-partial",
                "document_id": "doc-1",
                "content": "Partial replication",
                "vector": [0.5, 0.5, 0.5],
                "library_id": "lib-1",
            }

            write_task = asyncio.create_task(
                coordinator.write(command_type="create_chunk", command=chunk_command)
            )

            await asyncio.sleep(0.05)

            # Manually replicate to ONLY ONE follower (partial replication)
            follower_1 = followers[0]
            leader_term = await leader.get_term()

            entries = [
                {
                    "term": leader.persistent.log[0].term,
                    "index": leader.persistent.log[0].index,
                    "command": leader.persistent.log[0].command,
                    "command_type": leader.persistent.log[0].command_type,
                }
            ]

            term, success, match_index = await follower_1.handle_append_entries(
                term=leader_term,
                leader_id=leader.node_id,
                prev_log_index=0,
                prev_log_term=0,
                entries=entries,
                leader_commit=0,  # Not committed yet
            )

            assert success is True
            assert len(follower_1.persistent.log) == 1

            # Verify: follower-2 does NOT have the entry
            assert len(followers[1].persistent.log) == 0

            # LEADER DIES
            await leader.stop()

            # Write should timeout
            with pytest.raises(TimeoutError):
                await write_task

            # Now we have:
            # - Leader (dead): has entry
            # - Follower-1: has entry (not committed)
            # - Follower-2: does NOT have entry
            #
            # If new election happens:
            # - Follower-1 might win (has the entry, will commit it)
            # - Follower-2 might win (doesn't have entry, entry is lost)
            #
            # Both outcomes are SAFE (Raft guarantees consistency)

            # Verify: No entries were applied (none committed)
            for node_id, entries in applied.items():
                assert len(entries) == 0

        finally:
            for node in nodes:
                if node != leader:
                    await node.stop()

    async def test_leader_dies_after_commit_before_response(self, three_node_cluster):
        """Test: Leader dies AFTER entry is committed but BEFORE sending response.

        Scenario:
        1. Leader appends entry and replicates to majority
        2. Leader commits entry (advances commit_index)
        3. All nodes apply entry to state machine
        4. Leader DIES before write() can return success to client
        5. Client times out waiting for response

        Expected behavior:
        - Entry IS committed on majority
        - Chunk IS created on all nodes
        - Client gets timeout (doesn't know it succeeded!)
        - If client retries: Idempotency prevents duplicate
        - Data is SAFE and consistent
        """
        nodes = [RaftNode(config) for config in three_node_cluster]
        for node in nodes:
            await node.start()

        # Setup state machines
        repos = {}
        for node in nodes:
            repos[node.node_id] = {
                "chunk": InMemoryChunkRepository(),
                "document": InMemoryDocumentRepository(),
                "library": InMemoryLibraryRepository(),
            }

            # Create document on each node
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
            await repos[node.node_id]["document"].create(doc)

            state_machine = RaftStateMachine(
                chunk_repo=repos[node.node_id]["chunk"],
                document_repo=repos[node.node_id]["document"],
                library_repo=repos[node.node_id]["library"],
                index_manager=None,
            )

            async def make_callback(sm):
                async def callback(entry: LogEntry):
                    await sm.apply_log_entry(entry)

                return callback

            node.set_state_machine_callback(await make_callback(state_machine))

        try:
            # Setup leader
            leader = nodes[0]
            await leader._become_follower(1)
            await leader._become_candidate()
            await leader._become_leader()

            followers = nodes[1:]
            for follower in followers:
                await follower._become_follower(2)

            coordinator = RaftWriteCoordinator(leader, commit_timeout_seconds=2.0)

            # Start full replication in background
            replication_running = True

            async def replicate_continuously():
                while replication_running:
                    await asyncio.sleep(0.02)
                    if not await leader.is_leader():
                        break

                    for follower in followers:
                        leader_term = await leader.get_term()
                        leader_commit = leader.volatile.commit_index

                        entries = [
                            {
                                "term": e.term,
                                "index": e.index,
                                "command": e.command,
                                "command_type": e.command_type,
                            }
                            for e in leader.persistent.log
                        ]

                        if entries:
                            term, success, match_index = await follower.handle_append_entries(
                                term=leader_term,
                                leader_id=leader.node_id,
                                prev_log_index=0,
                                prev_log_term=0,
                                entries=entries,
                                leader_commit=leader_commit,
                            )

                            if success:
                                leader.leader.match_index[follower.node_id] = len(
                                    leader.persistent.log
                                )
                                await leader._update_commit_index()

            replication_task = asyncio.create_task(replicate_continuously())

            try:
                # Start write
                from datetime import UTC, datetime

                chunk_command = {
                    "chunk_id": "chunk-committed",
                    "document_id": "doc-1",
                    "content": "This will be committed",
                    "vector": [0.9, 0.8, 0.7],
                    "library_id": "lib-1",
                    "start_offset": 0,
                    "end_offset": 20,
                    "metadata": {},
                    "created_at": datetime.now(UTC).isoformat(),
                }

                write_task = asyncio.create_task(
                    coordinator.write(command_type="create_chunk", command=chunk_command)
                )

                # Wait for commit to happen
                for _ in range(20):  # Wait up to 0.4s
                    await asyncio.sleep(0.02)
                    if leader.volatile.commit_index >= 1:
                        break

                # Verify entry is committed
                assert leader.volatile.commit_index == 1

                # Wait for application on all nodes
                await asyncio.sleep(0.1)

                # Verify chunk exists on ALL nodes
                for node_id, node_repos in repos.items():
                    chunk = await node_repos["chunk"].get_by_id("chunk-committed")
                    assert chunk is not None, f"Chunk should exist on {node_id}"
                    assert chunk.content == "This will be committed"

                # NOW kill the leader BEFORE it can return response
                replication_running = False
                await leader.stop()

                # Write might succeed or timeout depending on timing
                # If it times out, that's the bug scenario we're testing
                try:
                    result = await asyncio.wait_for(write_task, timeout=0.5)
                    # If we get here, leader responded before dying (lucky timing)
                    assert result["success"] is True
                except (asyncio.TimeoutError, TimeoutError):
                    # This is the bug scenario:
                    # - Entry IS committed
                    # - Chunk IS created
                    # - But client doesn't know (got timeout)
                    # - Client might retry, creating potential duplicate
                    pass

                # KEY POINT: Even though client timed out,
                # the chunk WAS created on all nodes
                for node_id, node_repos in repos.items():
                    chunk = await node_repos["chunk"].get_by_id("chunk-committed")
                    assert chunk is not None, f"Chunk exists on {node_id} despite client timeout"

            finally:
                replication_running = False
                replication_task.cancel()
                try:
                    await replication_task
                except asyncio.CancelledError:
                    pass

        finally:
            for node in nodes:
                if node != leader:
                    await node.stop()

    async def test_timeout_provides_no_information_about_success(self, three_node_cluster):
        """Test: Client timeout doesn't indicate whether operation succeeded.

        This demonstrates Bug #2: When a client gets a timeout, it has no way
        to know if:
        - Entry was never replicated (safe to retry)
        - Entry was replicated but commit didn't finish (unclear if safe to retry)
        - Entry was committed but response was lost (NOT safe to retry without idempotency)

        This makes it very difficult for clients to implement correct retry logic.
        """
        nodes = [RaftNode(config) for config in three_node_cluster]
        for node in nodes:
            await node.start()

        try:
            leader = nodes[0]
            await leader._become_follower(1)
            await leader._become_candidate()
            await leader._become_leader()

            for follower in nodes[1:]:
                await follower._become_follower(2)

            # Use very short timeout to force timeout
            coordinator = RaftWriteCoordinator(leader, commit_timeout_seconds=0.001)

            chunk_command = {
                "chunk_id": "chunk-timeout-test",
                "document_id": "doc-1",
                "content": "Will this succeed?",
                "vector": [0.1, 0.2, 0.3],
                "library_id": "lib-1",
            }

            # Try write with short timeout
            with pytest.raises(TimeoutError):
                await coordinator.write(command_type="create_chunk", command=chunk_command)

            # Client got timeout, but has NO information about:
            # - Was entry appended to leader's log? (maybe)
            # - Was entry replicated to any followers? (unknown)
            # - Is it safe to retry? (unclear)
            #
            # This is Bug #2: No visibility into operation state after timeout
            # The error message provides no indication of operation state or retry safety

        finally:
            for node in nodes:
                await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
