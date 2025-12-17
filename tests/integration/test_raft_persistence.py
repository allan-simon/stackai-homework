"""Integration tests for Raft log persistence.

These tests verify that Raft state (term, voted_for, log) survives node restarts,
which is critical for correctness according to the Raft paper.
"""

import pytest

from vectordb.clustering.raft_config import RaftClusterConfig, RaftNodeConfig
from vectordb.clustering.raft_node import RaftNode
from vectordb.clustering.raft_state import LogEntry
from vectordb.repositories.raft_persistence import RaftPersistenceRepository
from vectordb.storage.database import Database


class TestRaftPersistence:
    """Test Raft persistent state survives restarts."""

    @pytest.fixture
    async def db(self, tmp_path):
        """Create a test database."""
        db_path = tmp_path / "test_raft.db"
        db = Database(db_path)
        await db.initialize()
        return db

    @pytest.fixture
    def config(self):
        """Create a test cluster configuration."""
        return RaftClusterConfig(
            node_id="node-1",
            nodes=[
                RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
                RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
                RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
            ],
        )

    async def test_persistence_repo_saves_and_loads_state(self, db):
        """Test that RaftPersistenceRepository saves and loads state correctly."""
        repo = RaftPersistenceRepository(db, "node-1")

        # Save state
        await repo.save_state(current_term=5, voted_for="node-2")

        # Load state
        current_term, voted_for = await repo.load_state()
        assert current_term == 5
        assert voted_for == "node-2"

    async def test_persistence_repo_saves_and_loads_log(self, db):
        """Test that RaftPersistenceRepository saves and loads log entries."""
        repo = RaftPersistenceRepository(db, "node-1")

        # Create log entries
        entries = [
            LogEntry(term=1, index=1, command_type="create_chunk", command={"id": "chunk-1"}),
            LogEntry(term=1, index=2, command_type="create_chunk", command={"id": "chunk-2"}),
            LogEntry(term=2, index=3, command_type="delete_chunk", command={"id": "chunk-1"}),
        ]

        # Save entries
        await repo.append_log_entries(entries)

        # Load entries
        loaded_entries = await repo.load_log()
        assert len(loaded_entries) == 3
        assert loaded_entries[0].term == 1
        assert loaded_entries[0].index == 1
        assert loaded_entries[0].command_type == "create_chunk"
        assert loaded_entries[0].command == {"id": "chunk-1"}
        assert loaded_entries[2].term == 2

    async def test_persistence_repo_truncates_log(self, db):
        """Test that log truncation works correctly."""
        repo = RaftPersistenceRepository(db, "node-1")

        # Save 5 entries
        entries = [
            LogEntry(term=1, index=i, command_type="test", command={"n": i})
            for i in range(1, 6)
        ]
        await repo.append_log_entries(entries)

        # Truncate from index 3 onwards
        await repo.truncate_log(3)

        # Verify only first 2 entries remain
        loaded_entries = await repo.load_log()
        assert len(loaded_entries) == 2
        assert loaded_entries[0].index == 1
        assert loaded_entries[1].index == 2

    async def test_raft_node_loads_persisted_state_on_startup(self, db, config):
        """Test that RaftNode loads persisted state when starting."""
        # Create persistence repo and save some state
        repo = RaftPersistenceRepository(db, "node-1")
        await repo.save_state(current_term=10, voted_for="node-3")
        entries = [
            LogEntry(term=8, index=1, command_type="test", command={"msg": "hello"}),
            LogEntry(term=9, index=2, command_type="test", command={"msg": "world"}),
        ]
        await repo.append_log_entries(entries)

        # Create a new RaftNode with persistence
        node = RaftNode(config, repo)
        await node.start()

        try:
            # Verify state was loaded
            assert await node.get_term() == 10
            assert node.persistent.voted_for == "node-3"
            assert len(node.persistent.log) == 2
            assert node.persistent.log[0].command == {"msg": "hello"}
            assert node.persistent.log[1].command == {"msg": "world"}
        finally:
            await node.stop()

    async def test_raft_node_persists_state_changes(self, db, config):
        """Test that RaftNode persists state changes during operation."""
        repo = RaftPersistenceRepository(db, "node-1")
        node = RaftNode(config, repo)
        await node.start()

        try:
            # Become candidate (increments term, votes for self)
            await node._become_candidate()

            # State should be persisted immediately
            current_term, voted_for = await repo.load_state()
            assert current_term == 1  # Incremented from 0
            assert voted_for == "node-1"  # Voted for self

            # Become leader and append entry
            await node._become_leader()
            await node.append_entry(command={"test": "data"}, command_type="test_command")

            # Log entry should be persisted
            loaded_log = await repo.load_log()
            assert len(loaded_log) == 1
            assert loaded_log[0].command == {"test": "data"}
            assert loaded_log[0].command_type == "test_command"
        finally:
            await node.stop()

    async def test_raft_node_without_persistence_works(self, config):
        """Test that RaftNode still works without persistence (backward compatibility)."""
        # Create node without persistence repo (like tests used to do)
        node = RaftNode(config)
        await node.start()

        try:
            # Should work fine, just won't persist anything
            await node._become_candidate()
            assert await node.get_term() == 1
            assert node.persistent.voted_for == "node-1"

            await node._become_leader()
            index = await node.append_entry(command={"test": "data"}, command_type="test")
            assert index == 1
            assert len(node.persistent.log) == 1
        finally:
            await node.stop()

    async def test_log_persists_across_restarts(self, db, config):
        """Test the critical bug fix: log entries survive node restarts."""
        repo = RaftPersistenceRepository(db, "node-1")

        # Start node, append some entries, stop
        node1 = RaftNode(config, repo)
        await node1.start()
        await node1._become_leader()
        await node1.append_entry(command={"id": "chunk-1"}, command_type="create_chunk")
        await node1.append_entry(command={"id": "chunk-2"}, command_type="create_chunk")
        await node1.stop()

        # Restart node (simulate chaos monkey restart)
        node2 = RaftNode(config, repo)
        await node2.start()

        try:
            # Verify log was restored from disk
            assert len(node2.persistent.log) == 2
            assert node2.persistent.log[0].command == {"id": "chunk-1"}
            assert node2.persistent.log[1].command == {"id": "chunk-2"}
        finally:
            await node2.stop()
