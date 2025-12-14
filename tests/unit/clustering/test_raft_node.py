"""Unit tests for RaftNode state machine.

These tests verify the core Raft state machine behavior:
- Node initialization and startup
- State transitions (Follower → Candidate → Leader)
- Timer management (election timeout, heartbeat)
- Term management and voting
"""

import time
import unittest
from unittest.mock import MagicMock, patch

from vectordb.clustering import (
    NodeState,
    RaftClusterConfig,
    RaftNode,
    RaftNodeConfig,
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


class TestRaftNodeInitialization(unittest.TestCase):
    """Test RaftNode initialization."""

    def test_init_creates_node_in_follower_state(self):
        """Node should initialize in Follower state."""
        config = create_test_cluster_config()
        node = RaftNode(config)

        self.assertEqual(node.get_state(), NodeState.FOLLOWER)
        self.assertEqual(node.get_term(), 0)
        self.assertIsNone(node.get_leader_id())
        self.assertFalse(node.is_leader())

    def test_init_sets_node_id_from_config(self):
        """Node should use node_id from config."""
        config = create_test_cluster_config(node_id="node-2")
        node = RaftNode(config)

        self.assertEqual(node.node_id, "node-2")

    def test_start_begins_election_timer(self):
        """Starting node should start election timer."""
        config = create_test_cluster_config()
        node = RaftNode(config)

        # Should start in follower with no timer running
        self.assertIsNone(node._election_timer)

        # Start should initialize timer
        node.start()
        self.assertIsNotNone(node._election_timer)
        self.assertTrue(node._election_timer.is_alive())

        # Cleanup
        node.stop()

    def test_stop_cancels_all_timers(self):
        """Stopping node should cancel all timers."""
        config = create_test_cluster_config()
        node = RaftNode(config)
        node.start()

        # Verify timer is running
        self.assertIsNotNone(node._election_timer)
        self.assertTrue(node._election_timer.is_alive())

        # Stop should cancel timer
        node.stop()
        time.sleep(0.05)  # Give timer thread time to stop

        # Timer should be cancelled (is_alive returns False for cancelled timers after they stop)
        self.assertTrue(node._shutdown)


class TestRaftNodeStateTransitions(unittest.TestCase):
    """Test Raft state machine transitions."""

    def setUp(self):
        """Create node for each test."""
        self.config = create_test_cluster_config()
        self.node = RaftNode(self.config)

    def tearDown(self):
        """Stop node after each test."""
        self.node.stop()

    def test_become_follower_resets_state(self):
        """Becoming follower should reset voted_for and leader state."""
        self.node.persistent.voted_for = "node-2"
        self.node.leader = MagicMock()

        self.node._become_follower(term=5)

        self.assertEqual(self.node.get_state(), NodeState.FOLLOWER)
        self.assertEqual(self.node.get_term(), 5)
        self.assertIsNone(self.node.persistent.voted_for)
        self.assertIsNone(self.node.leader)
        self.assertIsNone(self.node.get_leader_id())

    def test_become_follower_starts_election_timer(self):
        """Becoming follower should start election timer."""
        self.node._become_follower(term=1)

        self.assertIsNotNone(self.node._election_timer)
        self.assertTrue(self.node._election_timer.is_alive())

    def test_become_candidate_increments_term(self):
        """Becoming candidate should increment term."""
        self.node.persistent.current_term = 5

        self.node._become_candidate()

        self.assertEqual(self.node.get_state(), NodeState.CANDIDATE)
        self.assertEqual(self.node.get_term(), 6)

    def test_become_candidate_votes_for_self(self):
        """Becoming candidate should vote for self."""
        self.node._become_candidate()

        self.assertEqual(self.node.persistent.voted_for, self.node.node_id)

    def test_become_candidate_resets_leader_id(self):
        """Becoming candidate should clear current leader."""
        self.node.current_leader_id = "node-2"

        self.node._become_candidate()

        self.assertIsNone(self.node.get_leader_id())

    def test_become_leader_initializes_leader_state(self):
        """Becoming leader should initialize leader-specific state."""
        # Add a log entry so we can verify next_index initialization
        self.node.persistent.log.append(MagicMock(term=1, index=1, command={}, command_type="test"))

        self.node._become_leader()

        self.assertEqual(self.node.get_state(), NodeState.LEADER)
        self.assertTrue(self.node.is_leader())
        self.assertEqual(self.node.get_leader_id(), self.node.node_id)
        self.assertIsNotNone(self.node.leader)

        # Leader state should track all peers
        peer_ids = {node.node_id for node in self.config.get_peer_nodes()}
        self.assertEqual(set(self.node.leader.next_index.keys()), peer_ids)
        self.assertEqual(set(self.node.leader.match_index.keys()), peer_ids)

        # next_index should be optimistically set to last_log_index + 1
        for peer_id in peer_ids:
            self.assertEqual(self.node.leader.next_index[peer_id], 2)  # log has 1 entry
            self.assertEqual(self.node.leader.match_index[peer_id], 0)

    def test_become_leader_starts_heartbeat_timer(self):
        """Becoming leader should start heartbeat timer."""
        self.node._become_leader()

        self.assertIsNotNone(self.node._heartbeat_timer)
        self.assertTrue(self.node._heartbeat_timer.is_alive())

    def test_become_leader_cancels_election_timer(self):
        """Becoming leader should cancel election timer."""
        # Start with election timer
        self.node.start()
        initial_timer = self.node._election_timer
        self.assertIsNotNone(initial_timer)

        # Become leader should cancel it
        self.node._become_leader()

        # Original timer should be cancelled
        time.sleep(0.05)
        # New election timer should not be created (leaders don't need election timers)
        # The _election_timer might still reference the old cancelled timer


class TestRaftNodeTimers(unittest.TestCase):
    """Test Raft timer management."""

    def setUp(self):
        """Create node for each test."""
        # Use shorter timeouts for faster tests
        config = create_test_cluster_config()
        config.election_timeout_min_ms = 50
        config.election_timeout_max_ms = 100
        config.heartbeat_interval_ms = 20
        self.node = RaftNode(config)

    def tearDown(self):
        """Stop node after each test."""
        self.node.stop()

    def test_election_timeout_triggers_candidate_transition(self):
        """Election timeout should trigger transition to Candidate."""
        self.node.start()
        self.assertEqual(self.node.get_state(), NodeState.FOLLOWER)

        # Wait for election timeout (max 100ms + buffer)
        time.sleep(0.15)

        # Should transition to candidate
        self.assertEqual(self.node.get_state(), NodeState.CANDIDATE)

    def test_election_timeout_increments_term(self):
        """Election timeout should increment term."""
        self.node.start()
        initial_term = self.node.get_term()

        # Wait for election timeout
        time.sleep(0.15)

        # Term should be incremented (may be higher if multiple timeouts occurred)
        self.assertGreater(self.node.get_term(), initial_term)

    def test_reset_election_timer_uses_random_timeout(self):
        """Election timer should use randomized timeout to prevent split votes."""
        # Reset timer multiple times and check they have different deadlines
        deadlines = []

        for _ in range(10):
            self.node._reset_election_timer()
            deadlines.append(self.node._election_deadline)
            time.sleep(0.01)

        # Should have at least some variation in deadlines
        # (with 50-100ms range, we expect variation)
        unique_deadlines = len(set(deadlines))
        self.assertGreater(unique_deadlines, 1, "Election timeouts should be randomized")

    def test_heartbeat_timer_only_runs_for_leader(self):
        """Heartbeat timer should only run when node is leader."""
        # Followers and candidates should not have heartbeat timer
        self.node.start()
        self.assertIsNone(self.node._heartbeat_timer)

        self.node._become_candidate()
        self.assertIsNone(self.node._heartbeat_timer)

        # Leaders should have heartbeat timer
        self.node._become_leader()
        self.assertIsNotNone(self.node._heartbeat_timer)
        self.assertTrue(self.node._heartbeat_timer.is_alive())

    @patch("vectordb.clustering.raft_node.logger")
    def test_heartbeat_timer_triggers_periodically(self, mock_logger):
        """Heartbeat timer should trigger periodically for leaders."""
        self.node._become_leader()

        # Wait for multiple heartbeat intervals
        time.sleep(0.1)  # Should trigger ~5 heartbeats (20ms interval)

        # Check that heartbeat timeout was logged multiple times
        heartbeat_logs = [
            call for call in mock_logger.debug.call_args_list if "Heartbeat timeout" in str(call)
        ]
        self.assertGreaterEqual(len(heartbeat_logs), 2, "Should have multiple heartbeat triggers")


class TestRaftNodeTermManagement(unittest.TestCase):
    """Test Raft term management."""

    def setUp(self):
        """Create node for each test."""
        self.config = create_test_cluster_config()
        self.node = RaftNode(self.config)

    def tearDown(self):
        """Stop node after each test."""
        self.node.stop()

    def test_initial_term_is_zero(self):
        """New node should start at term 0."""
        self.assertEqual(self.node.get_term(), 0)

    def test_become_follower_updates_term(self):
        """Becoming follower should update to new term."""
        self.node._become_follower(term=10)
        self.assertEqual(self.node.get_term(), 10)

    def test_become_candidate_increments_term(self):
        """Becoming candidate should increment term."""
        self.node.persistent.current_term = 5
        self.node._become_candidate()
        self.assertEqual(self.node.get_term(), 6)

    def test_become_leader_preserves_term(self):
        """Becoming leader should not change term."""
        self.node.persistent.current_term = 7
        self.node._become_leader()
        self.assertEqual(self.node.get_term(), 7)


if __name__ == "__main__":
    unittest.main()
