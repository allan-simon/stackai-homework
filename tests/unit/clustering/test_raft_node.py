"""Unit tests for RaftNode state machine.

These tests focus on observable behavior through the public API,
avoiding brittle timing tests and implementation details.

Integration tests (future PRs) will test actual RPC interactions
and timer-based state transitions in a more realistic environment.
"""

from unittest.mock import MagicMock

import pytest

from vectordb.clustering import (
    NodeState,
    RaftClusterConfig,
    RaftNode,
    RaftNodeConfig,
    RaftPersistentState,
    RaftVolatileState,
)


def create_test_cluster_config(node_id: str = "node-1") -> RaftClusterConfig:
    """Create a test cluster configuration with 3 nodes."""
    return RaftClusterConfig(
        node_id=node_id,
        nodes=[
            RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
            RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
            RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
        ],
        election_timeout_min_ms=100,
        election_timeout_max_ms=200,
        heartbeat_interval_ms=30,
    )


class TestRaftNodeInitialization:
    """Test RaftNode initialization and basic state."""

    async def test_init_creates_node_in_follower_state(self):
        """Node should initialize in Follower state."""
        config = create_test_cluster_config()
        node = RaftNode(config)

        assert await node.get_state() == NodeState.FOLLOWER
        assert await node.get_term() == 0
        assert await node.get_leader_id() is None
        assert await node.is_leader() is False

    async def test_init_sets_node_id_from_config(self):
        """Node should use node_id from config."""
        config = create_test_cluster_config(node_id="node-2")
        node = RaftNode(config)

        assert node.node_id == "node-2"

    async def test_init_stores_cluster_config(self):
        """Node should store cluster configuration."""
        config = create_test_cluster_config()
        node = RaftNode(config)

        assert node.config == config
        assert len(node.config.nodes) == 3

    async def test_stop_sets_shutdown_flag(self):
        """Stopping node should set shutdown flag."""
        config = create_test_cluster_config()
        node = RaftNode(config)
        await node.start()
        await node.stop()

        assert node._shutdown is True


class TestRaftNodePublicAPI:
    """Test RaftNode public API methods."""

    @pytest.fixture(autouse=True)
    async def setup_teardown(self):
        """Setup and teardown for each test."""
        self.config = create_test_cluster_config()
        self.node = RaftNode(self.config)
        yield
        await self.node.stop()

    async def test_get_state_returns_current_state(self):
        """get_state should return current Raft state."""
        assert await self.node.get_state() == NodeState.FOLLOWER

        # Directly modify state to test getter (avoid calling private methods)
        self.node.state = NodeState.CANDIDATE
        assert await self.node.get_state() == NodeState.CANDIDATE

        self.node.state = NodeState.LEADER
        assert await self.node.get_state() == NodeState.LEADER

    async def test_get_term_returns_current_term(self):
        """get_term should return current term."""
        assert await self.node.get_term() == 0

        # Directly modify term to test getter
        self.node.persistent.current_term = 5
        assert await self.node.get_term() == 5

    async def test_get_leader_id_returns_none_initially(self):
        """get_leader_id should return None when no leader is known."""
        assert await self.node.get_leader_id() is None

    async def test_get_leader_id_returns_leader_when_set(self):
        """get_leader_id should return leader ID when known."""
        self.node.current_leader_id = "node-2"
        assert await self.node.get_leader_id() == "node-2"

    async def test_is_leader_returns_false_for_follower(self):
        """is_leader should return False for followers."""
        self.node.state = NodeState.FOLLOWER
        assert await self.node.is_leader() is False

    async def test_is_leader_returns_false_for_candidate(self):
        """is_leader should return False for candidates."""
        self.node.state = NodeState.CANDIDATE
        assert await self.node.is_leader() is False

    async def test_is_leader_returns_true_for_leader(self):
        """is_leader should return True for leaders."""
        self.node.state = NodeState.LEADER
        assert await self.node.is_leader() is True


class TestRaftPersistentState:
    """Test RaftPersistentState data structure."""

    def test_default_initialization(self):
        """Persistent state should initialize with correct defaults."""
        state = RaftPersistentState()

        assert state.current_term == 0
        assert state.voted_for is None
        assert state.log == []

    def test_can_set_term(self):
        """Should be able to set and read term."""
        state = RaftPersistentState()
        state.current_term = 5

        assert state.current_term == 5

    def test_can_set_voted_for(self):
        """Should be able to set and read voted_for."""
        state = RaftPersistentState()
        state.voted_for = "node-2"

        assert state.voted_for == "node-2"

    def test_log_is_mutable_list(self):
        """Log should be a mutable list."""
        state = RaftPersistentState()

        entry = MagicMock(term=1, index=1)
        state.log.append(entry)

        assert len(state.log) == 1
        assert state.log[0] == entry


class TestRaftVolatileState:
    """Test RaftVolatileState data structure."""

    def test_default_initialization(self):
        """Volatile state should initialize with correct defaults."""
        state = RaftVolatileState()

        assert state.commit_index == 0
        assert state.last_applied == 0

    def test_can_update_commit_index(self):
        """Should be able to update commit_index."""
        state = RaftVolatileState()
        state.commit_index = 10

        assert state.commit_index == 10

    def test_can_update_last_applied(self):
        """Should be able to update last_applied."""
        state = RaftVolatileState()
        state.last_applied = 5

        assert state.last_applied == 5


class TestRaftClusterConfiguration:
    """Test cluster configuration helpers."""

    def test_majority_size_for_three_nodes(self):
        """3-node cluster should have majority size of 2."""
        config = create_test_cluster_config()
        assert config.majority_size == 2

    def test_majority_size_for_five_nodes(self):
        """5-node cluster should have majority size of 3."""
        nodes = [
            RaftNodeConfig(node_id=f"node-{i}", host="localhost", port=9000 + i)
            for i in range(1, 6)
        ]
        config = RaftClusterConfig(node_id="node-1", nodes=nodes)

        assert config.majority_size == 3

    def test_majority_size_for_one_node(self):
        """1-node cluster should have majority size of 1."""
        nodes = [RaftNodeConfig(node_id="node-1", host="localhost", port=9001)]
        config = RaftClusterConfig(node_id="node-1", nodes=nodes)

        assert config.majority_size == 1

    def test_get_peer_nodes_excludes_self(self):
        """get_peer_nodes should return all nodes except this one."""
        config = create_test_cluster_config(node_id="node-2")
        peers = config.get_peer_nodes()

        assert len(peers) == 2
        peer_ids = {peer.node_id for peer in peers}
        assert peer_ids == {"node-1", "node-3"}

    def test_get_this_node_returns_correct_node(self):
        """get_this_node should return the node matching node_id."""
        config = create_test_cluster_config(node_id="node-2")
        this_node = config.get_this_node()

        assert this_node.node_id == "node-2"
        assert this_node.port == 9002


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
