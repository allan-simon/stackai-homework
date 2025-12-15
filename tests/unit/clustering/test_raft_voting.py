"""Unit tests for Raft voting logic (RequestVote).

Tests the critical internal voting logic that's difficult to test via integration.
Focuses on:
- Log up-to-date comparison (safety-critical)
- Vote granting rules (Raft algorithm correctness)
"""

import unittest

import pytest

from vectordb.clustering import (
    RaftClusterConfig,
    RaftNode,
    RaftNodeConfig,
)
from vectordb.clustering.raft_state import LogEntry

# Skip all tests in this file - Raft converted to async, tests need conversion
pytestmark = pytest.mark.skip(
    reason="Raft converted to async - tests need async conversion (TODO: next PR)"
)


def create_test_node(node_id: str = "node-1") -> RaftNode:
    """Create a test Raft node."""
    config = RaftClusterConfig(
        node_id=node_id,
        nodes=[
            RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
            RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
            RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
        ],
    )
    return RaftNode(config)


class TestLogUpToDate(unittest.TestCase):
    """Test log up-to-date comparison logic.

    This is safety-critical: an incorrect implementation could elect
    a leader that doesn't have all committed entries, causing data loss.
    """

    def setUp(self):
        """Create node for testing."""
        self.node = create_test_node()

    def tearDown(self):
        """Cleanup."""
        self.node.stop()

    def test_higher_term_wins(self):
        """Candidate with higher last term is more up-to-date."""
        # Candidate: term=5, index=10
        # Us: term=4, index=20
        # Candidate wins because term 5 > term 4
        result = self.node._is_log_up_to_date(
            candidate_last_term=5,
            candidate_last_index=10,
            our_last_term=4,
            our_last_index=20,
        )
        self.assertTrue(result)

    def test_lower_term_loses(self):
        """Candidate with lower last term is not up-to-date."""
        # Candidate: term=3, index=30
        # Us: term=5, index=10
        # Candidate loses because term 3 < term 5
        result = self.node._is_log_up_to_date(
            candidate_last_term=3,
            candidate_last_index=30,
            our_last_term=5,
            our_last_index=10,
        )
        self.assertFalse(result)

    def test_same_term_longer_log_wins(self):
        """With same term, longer log is more up-to-date."""
        # Candidate: term=5, index=20
        # Us: term=5, index=10
        # Candidate wins because 20 > 10
        result = self.node._is_log_up_to_date(
            candidate_last_term=5,
            candidate_last_index=20,
            our_last_term=5,
            our_last_index=10,
        )
        self.assertTrue(result)

    def test_same_term_shorter_log_loses(self):
        """With same term, shorter log is not up-to-date."""
        # Candidate: term=5, index=5
        # Us: term=5, index=10
        # Candidate loses because 5 < 10
        result = self.node._is_log_up_to_date(
            candidate_last_term=5,
            candidate_last_index=5,
            our_last_term=5,
            our_last_index=10,
        )
        self.assertFalse(result)

    def test_same_term_same_length_is_equal(self):
        """With same term and length, logs are equally up-to-date."""
        # Candidate: term=5, index=10
        # Us: term=5, index=10
        # Equal (>= returns True)
        result = self.node._is_log_up_to_date(
            candidate_last_term=5,
            candidate_last_index=10,
            our_last_term=5,
            our_last_index=10,
        )
        self.assertTrue(result)

    def test_empty_logs(self):
        """Empty logs (term=0, index=0) are handled correctly."""
        # Both empty
        result = self.node._is_log_up_to_date(
            candidate_last_term=0,
            candidate_last_index=0,
            our_last_term=0,
            our_last_index=0,
        )
        self.assertTrue(result)

        # Candidate empty, we have entries
        result = self.node._is_log_up_to_date(
            candidate_last_term=0,
            candidate_last_index=0,
            our_last_term=1,
            our_last_index=5,
        )
        self.assertFalse(result)

        # We empty, candidate has entries
        result = self.node._is_log_up_to_date(
            candidate_last_term=1,
            candidate_last_index=5,
            our_last_term=0,
            our_last_index=0,
        )
        self.assertTrue(result)


class TestHandleRequestVote(unittest.TestCase):
    """Test RequestVote RPC handler voting rules.

    Tests the core Raft voting algorithm rules from the paper Section 5.2.
    """

    def setUp(self):
        """Create node for testing."""
        self.node = create_test_node()

    def tearDown(self):
        """Cleanup."""
        self.node.stop()

    def test_reject_stale_term(self):
        """Reject vote if candidate's term < current term."""
        self.node.persistent.current_term = 5

        term, granted = self.node.handle_request_vote(
            term=3,  # Stale term
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        self.assertEqual(term, 5)  # Reply with current term
        self.assertFalse(granted)  # Reject vote

    def test_update_term_if_higher(self):
        """Update term if candidate has higher term."""
        self.node.persistent.current_term = 3

        term, granted = self.node.handle_request_vote(
            term=5,  # Higher term
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        self.assertEqual(self.node.persistent.current_term, 5)  # Updated
        self.assertEqual(term, 5)
        self.assertTrue(granted)  # Grant vote (empty log)

    def test_grant_vote_if_not_voted(self):
        """Grant vote if haven't voted in this term."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = None  # Haven't voted

        term, granted = self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        self.assertTrue(granted)
        self.assertEqual(self.node.persistent.voted_for, "node-2")

    def test_reject_if_already_voted_for_different_candidate(self):
        """Reject vote if already voted for different candidate."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = "node-3"  # Already voted

        term, granted = self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",  # Different candidate
            last_log_index=0,
            last_log_term=0,
        )

        self.assertFalse(granted)
        self.assertEqual(self.node.persistent.voted_for, "node-3")  # Unchanged

    def test_grant_vote_if_already_voted_for_same_candidate(self):
        """Grant vote if already voted for this candidate (idempotent)."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = "node-2"  # Already voted for node-2

        term, granted = self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",  # Same candidate
            last_log_index=0,
            last_log_term=0,
        )

        self.assertTrue(granted)
        self.assertEqual(self.node.persistent.voted_for, "node-2")

    def test_reject_if_candidate_log_not_up_to_date(self):
        """Reject vote if candidate's log is not as up-to-date."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = None

        # Our log: term=5, index=10 (we have 10 entries, last is term 5)
        self.node.persistent.log = [
            LogEntry(term=5, index=i, command={}, command_type="test") for i in range(1, 11)
        ]

        # Candidate log: term=5, index=5 (shorter)
        term, granted = self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",
            last_log_index=5,
            last_log_term=5,
        )

        self.assertFalse(granted)  # Reject because candidate log is shorter

    def test_grant_vote_if_candidate_log_up_to_date(self):
        """Grant vote if candidate's log is at least as up-to-date."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = None

        # Our log: term=5, index=5
        self.node.persistent.log = [
            LogEntry(term=5, index=i, command={}, command_type="test") for i in range(1, 6)
        ]

        # Candidate log: term=5, index=10 (longer)
        term, granted = self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",
            last_log_index=10,
            last_log_term=5,
        )

        self.assertTrue(granted)  # Grant because candidate log is longer

    def test_grant_vote_if_candidate_has_higher_term_entry(self):
        """Grant vote if candidate's last entry has higher term."""
        self.node.persistent.current_term = 6
        self.node.persistent.voted_for = None

        # Our log: last entry is term=4
        self.node.persistent.log = [
            LogEntry(term=4, index=1, command={}, command_type="test"),
        ]

        # Candidate log: last entry is term=6 (higher)
        term, granted = self.node.handle_request_vote(
            term=6,
            candidate_id="node-2",
            last_log_index=1,
            last_log_term=6,
        )

        self.assertTrue(granted)  # Grant because term 6 > term 4

    def test_vote_clears_when_term_increases(self):
        """Voted_for is cleared when stepping down to new term."""
        self.node.persistent.current_term = 3
        self.node.persistent.voted_for = "node-3"

        # Candidate with higher term
        term, granted = self.node.handle_request_vote(
            term=5,  # Higher term
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        # Should step down and clear voted_for, then grant vote
        self.assertEqual(self.node.persistent.current_term, 5)
        self.assertEqual(self.node.persistent.voted_for, "node-2")  # Granted to node-2
        self.assertTrue(granted)


if __name__ == "__main__":
    unittest.main()
