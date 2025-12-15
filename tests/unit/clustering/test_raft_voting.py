"""Unit tests for Raft voting logic (RequestVote).

Tests the critical internal voting logic that's difficult to test via integration.
Focuses on:
- Log up-to-date comparison (safety-critical)
- Vote granting rules (Raft algorithm correctness)
"""

import pytest

from vectordb.clustering import (
    RaftClusterConfig,
    RaftNode,
    RaftNodeConfig,
)
from vectordb.clustering.raft_state import LogEntry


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


class TestLogUpToDate:
    """Test log up-to-date comparison logic.

    This is safety-critical: an incorrect implementation could elect
    a leader that doesn't have all committed entries, causing data loss.
    """

    @pytest.fixture(autouse=True)
    async def setup_teardown(self):
        """Setup and teardown for each test."""
        self.node = create_test_node()
        yield
        await self.node.stop()

    async def test_higher_term_wins(self):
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
        assert result is True

    async def test_lower_term_loses(self):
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
        assert result is False

    async def test_same_term_longer_log_wins(self):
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
        assert result is True

    async def test_same_term_shorter_log_loses(self):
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
        assert result is False

    async def test_same_term_same_length_is_equal(self):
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
        assert result is True

    async def test_empty_logs(self):
        """Empty logs (term=0, index=0) are handled correctly."""
        # Both empty
        result = self.node._is_log_up_to_date(
            candidate_last_term=0,
            candidate_last_index=0,
            our_last_term=0,
            our_last_index=0,
        )
        assert result is True

        # Candidate empty, we have entries
        result = self.node._is_log_up_to_date(
            candidate_last_term=0,
            candidate_last_index=0,
            our_last_term=1,
            our_last_index=5,
        )
        assert result is False

        # We empty, candidate has entries
        result = self.node._is_log_up_to_date(
            candidate_last_term=1,
            candidate_last_index=5,
            our_last_term=0,
            our_last_index=0,
        )
        assert result is True


class TestHandleRequestVote:
    """Test RequestVote RPC handler voting rules.

    Tests the core Raft voting algorithm rules from the paper Section 5.2.
    """

    @pytest.fixture(autouse=True)
    async def setup_teardown(self):
        """Setup and teardown for each test."""
        self.node = create_test_node()
        yield
        await self.node.stop()

    async def test_reject_stale_term(self):
        """Reject vote if candidate's term < current term."""
        self.node.persistent.current_term = 5

        term, granted = await self.node.handle_request_vote(
            term=3,  # Stale term
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        assert term == 5  # Reply with current term
        assert granted is False  # Reject vote

    async def test_update_term_if_higher(self):
        """Update term if candidate has higher term."""
        self.node.persistent.current_term = 3

        term, granted = await self.node.handle_request_vote(
            term=5,  # Higher term
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        assert self.node.persistent.current_term == 5  # Updated
        assert term == 5
        assert granted is True  # Grant vote (empty log)

    async def test_grant_vote_if_not_voted(self):
        """Grant vote if haven't voted in this term."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = None  # Haven't voted

        term, granted = await self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        assert granted is True
        assert self.node.persistent.voted_for == "node-2"

    async def test_reject_if_already_voted_for_different_candidate(self):
        """Reject vote if already voted for different candidate."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = "node-3"  # Already voted

        term, granted = await self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",  # Different candidate
            last_log_index=0,
            last_log_term=0,
        )

        assert granted is False
        assert self.node.persistent.voted_for == "node-3"  # Unchanged

    async def test_grant_vote_if_already_voted_for_same_candidate(self):
        """Grant vote if already voted for this candidate (idempotent)."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = "node-2"  # Already voted for node-2

        term, granted = await self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",  # Same candidate
            last_log_index=0,
            last_log_term=0,
        )

        assert granted is True
        assert self.node.persistent.voted_for == "node-2"

    async def test_reject_if_candidate_log_not_up_to_date(self):
        """Reject vote if candidate's log is not as up-to-date."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = None

        # Our log: term=5, index=10 (we have 10 entries, last is term 5)
        self.node.persistent.log = [
            LogEntry(term=5, index=i, command={}, command_type="test") for i in range(1, 11)
        ]

        # Candidate log: term=5, index=5 (shorter)
        term, granted = await self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",
            last_log_index=5,
            last_log_term=5,
        )

        assert granted is False  # Reject because candidate log is shorter

    async def test_grant_vote_if_candidate_log_up_to_date(self):
        """Grant vote if candidate's log is at least as up-to-date."""
        self.node.persistent.current_term = 5
        self.node.persistent.voted_for = None

        # Our log: term=5, index=5
        self.node.persistent.log = [
            LogEntry(term=5, index=i, command={}, command_type="test") for i in range(1, 6)
        ]

        # Candidate log: term=5, index=10 (longer)
        term, granted = await self.node.handle_request_vote(
            term=5,
            candidate_id="node-2",
            last_log_index=10,
            last_log_term=5,
        )

        assert granted is True  # Grant because candidate log is longer

    async def test_grant_vote_if_candidate_has_higher_term_entry(self):
        """Grant vote if candidate's last entry has higher term."""
        self.node.persistent.current_term = 6
        self.node.persistent.voted_for = None

        # Our log: last entry is term=4
        self.node.persistent.log = [
            LogEntry(term=4, index=1, command={}, command_type="test"),
        ]

        # Candidate log: last entry is term=6 (higher)
        term, granted = await self.node.handle_request_vote(
            term=6,
            candidate_id="node-2",
            last_log_index=1,
            last_log_term=6,
        )

        assert granted is True  # Grant because term 6 > term 4

    async def test_vote_clears_when_term_increases(self):
        """Voted_for is cleared when stepping down to new term."""
        self.node.persistent.current_term = 3
        self.node.persistent.voted_for = "node-3"

        # Candidate with higher term
        term, granted = await self.node.handle_request_vote(
            term=5,  # Higher term
            candidate_id="node-2",
            last_log_index=0,
            last_log_term=0,
        )

        # Should step down and clear voted_for, then grant vote
        assert self.node.persistent.current_term == 5
        assert self.node.persistent.voted_for == "node-2"  # Granted to node-2
        assert granted is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
