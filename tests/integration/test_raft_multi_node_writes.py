"""Multi-node integration tests for distributed writes.

This test suite simulates a multi-node cluster by creating multiple RaftNode
instances and manually invoking their RPC handlers (simulating network calls).
This tests the full replication flow without needing actual HTTP servers.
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


class TestMultiNodeWrites:
    """Test distributed writes across multiple simulated nodes."""

    async def test_write_replicates_to_all_nodes(self, three_node_cluster):
        """Test that a write on the leader replicates to all followers."""
        # Create 3 nodes
        nodes = [RaftNode(config) for config in three_node_cluster]
        for node in nodes:
            await node.start()

        # Track applied entries on each node
        applied = {node.node_id: [] for node in nodes}

        async def make_callback(node_id):
            async def callback(entry: LogEntry):
                applied[node_id].append(entry)

            return callback

        for node in nodes:
            node.set_state_machine_callback(await make_callback(node.node_id))

        try:
            # Make node-1 the leader
            leader = nodes[0]
            await leader._become_follower(1)
            await leader._become_candidate()
            await leader._become_leader()

            # Followers acknowledge the leader
            for follower in nodes[1:]:
                await follower._become_follower(2)

            # Create write coordinator for leader
            coordinator = RaftWriteCoordinator(leader, commit_timeout_seconds=2.0)

            # Simulate heartbeat/replication by manually calling AppendEntries
            async def replicate_to_followers():
                """Simulate leader sending AppendEntries to followers."""
                while await leader.is_leader():
                    await asyncio.sleep(0.05)

                    # Leader sends AppendEntries to each follower
                    for follower in nodes[1:]:
                        # Get leader's current state
                        leader_term = await leader.get_term()
                        leader_commit = leader.volatile.commit_index

                        # Get next index for this follower
                        next_idx = leader.leader.next_index[follower.node_id]
                        prev_log_index = next_idx - 1
                        prev_log_term = 0
                        if prev_log_index > 0:
                            prev_entry = leader.persistent.log[prev_log_index - 1]
                            prev_log_term = prev_entry.term

                        # Get entries to send
                        entries = []
                        if next_idx <= len(leader.persistent.log):
                            for i in range(next_idx - 1, len(leader.persistent.log)):
                                entry = leader.persistent.log[i]
                                entries.append(
                                    {
                                        "term": entry.term,
                                        "index": entry.index,
                                        "command": entry.command,
                                        "command_type": entry.command_type,
                                    }
                                )

                        # Send AppendEntries to follower
                        term, success, match_index = await follower.handle_append_entries(
                            term=leader_term,
                            leader_id=leader.node_id,
                            prev_log_index=prev_log_index,
                            prev_log_term=prev_log_term,
                            entries=entries,
                            leader_commit=leader_commit,
                        )

                        # Update leader's tracking
                        if success:
                            if entries:
                                leader.leader.next_index[follower.node_id] = (
                                    entries[-1]["index"] + 1
                                )
                                leader.leader.match_index[follower.node_id] = entries[-1]["index"]
                            # Update commit index based on majority
                            await leader._update_commit_index()

            # Start replication task
            replication_task = asyncio.create_task(replicate_to_followers())

            try:
                # Write through coordinator
                result = await coordinator.write(
                    command_type="create_chunk",
                    command={"chunk_id": "chunk-1", "content": "test data"},
                )

                assert result["success"] is True

                # Wait for replication
                await asyncio.sleep(0.3)

                # All nodes should have applied the entry
                for node_id, entries in applied.items():
                    assert len(entries) >= 1, f"Node {node_id} should have applied entry"
                    assert entries[0].command_type == "create_chunk"
                    assert entries[0].command["chunk_id"] == "chunk-1"

                # All nodes should have the same log
                for node in nodes:
                    assert len(node.persistent.log) == 1
                    assert node.persistent.log[0].command["chunk_id"] == "chunk-1"

            finally:
                replication_task.cancel()
                try:
                    await replication_task
                except asyncio.CancelledError:
                    pass

        finally:
            for node in nodes:
                await node.stop()

    async def test_multiple_writes_stay_consistent(self, three_node_cluster):
        """Test that multiple writes maintain consistency across nodes."""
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
            # Setup leader
            leader = nodes[0]
            await leader._become_follower(1)
            await leader._become_candidate()
            await leader._become_leader()

            for follower in nodes[1:]:
                await follower._become_follower(2)

            coordinator = RaftWriteCoordinator(leader, commit_timeout_seconds=2.0)

            # Simplified replication (just copy log entries)
            async def simple_replication():
                while await leader.is_leader():
                    await asyncio.sleep(0.02)

                    # Copy leader's log to followers
                    for follower in nodes[1:]:
                        leader_term = await leader.get_term()
                        leader_log_len = len(leader.persistent.log)

                        # Send all entries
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
                            await follower.handle_append_entries(
                                term=leader_term,
                                leader_id=leader.node_id,
                                prev_log_index=0,
                                prev_log_term=0,
                                entries=entries,
                                leader_commit=leader.volatile.commit_index,
                            )

                            # Update leader tracking
                            leader.leader.match_index[follower.node_id] = leader_log_len
                            await leader._update_commit_index()

            replication_task = asyncio.create_task(simple_replication())

            try:
                # Write multiple entries
                for i in range(5):
                    result = await coordinator.write(
                        command_type="test_command",
                        command={"id": i},
                    )
                    assert result["success"] is True

                # Wait for full replication
                await asyncio.sleep(0.5)

                # All nodes should have all 5 entries
                for node in nodes:
                    assert len(node.persistent.log) == 5
                    for i in range(5):
                        assert node.persistent.log[i].command["id"] == i

                # All nodes should have applied all entries
                for node_id, entries in applied.items():
                    assert len(entries) == 5, f"Node {node_id} should have applied 5 entries"

            finally:
                replication_task.cancel()
                try:
                    await replication_task
                except asyncio.CancelledError:
                    pass

        finally:
            for node in nodes:
                await node.stop()

    async def test_leader_election_simulation(self, three_node_cluster):
        """Test leader election with multiple nodes."""
        nodes = [RaftNode(config) for config in three_node_cluster]
        for node in nodes:
            await node.start()

        try:
            # All start as followers
            for node in nodes:
                assert await node.get_state() == node.state.FOLLOWER

            # Make node-1 become candidate
            candidate = nodes[0]
            await candidate._become_candidate()

            candidate_term = await candidate.get_term()

            # Simulate RequestVote RPCs to other nodes
            votes = 1  # Candidate votes for itself
            for voter in nodes[1:]:
                term, vote_granted = await voter.handle_request_vote(
                    term=candidate_term,
                    candidate_id=candidate.node_id,
                    last_log_index=0,
                    last_log_term=0,
                )

                if vote_granted:
                    votes += 1

            # Should get majority (2 out of 3)
            assert votes >= 2

            # Candidate becomes leader
            await candidate._become_leader()
            assert await candidate.is_leader() is True

            # Notify followers
            for follower in nodes[1:]:
                await follower.handle_append_entries(
                    term=candidate_term,
                    leader_id=candidate.node_id,
                    prev_log_index=0,
                    prev_log_term=0,
                    entries=[],
                    leader_commit=0,
                )

                # Follower should recognize the leader
                assert await follower.get_leader_id() == candidate.node_id

        finally:
            for node in nodes:
                await node.stop()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
