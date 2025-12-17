"""Unit tests for Raft cluster configuration."""

import os
import unittest
from unittest.mock import patch

from vectordb.clustering import RaftClusterConfig, RaftNodeConfig, create_cluster_config_from_env


class TestRaftNodeConfig(unittest.TestCase):
    """Test RaftNodeConfig data class."""

    def test_get_url_returns_correct_format(self):
        """get_url should return http://host:port format."""
        config = RaftNodeConfig(node_id="node-1", host="localhost", port=9001)
        self.assertEqual(config.get_url(), "http://localhost:9001")

    def test_get_url_with_domain(self):
        """get_url should work with domain names."""
        config = RaftNodeConfig(node_id="node-1", host="raft-node-1.cluster.local", port=9001)
        self.assertEqual(config.get_url(), "http://raft-node-1.cluster.local:9001")


class TestRaftClusterConfig(unittest.TestCase):
    """Test RaftClusterConfig data class."""

    def setUp(self):
        """Create test cluster configuration."""
        self.nodes = [
            RaftNodeConfig(node_id="node-1", host="localhost", port=9001),
            RaftNodeConfig(node_id="node-2", host="localhost", port=9002),
            RaftNodeConfig(node_id="node-3", host="localhost", port=9003),
        ]
        self.config = RaftClusterConfig(node_id="node-1", nodes=self.nodes)

    def test_get_peer_nodes_excludes_self(self):
        """get_peer_nodes should return all nodes except this one."""
        peers = self.config.get_peer_nodes()

        self.assertEqual(len(peers), 2)
        peer_ids = {peer.node_id for peer in peers}
        self.assertEqual(peer_ids, {"node-2", "node-3"})
        self.assertNotIn("node-1", peer_ids)

    def test_get_this_node_returns_correct_node(self):
        """get_this_node should return the node matching node_id."""
        this_node = self.config.get_this_node()

        self.assertEqual(this_node.node_id, "node-1")
        self.assertEqual(this_node.host, "localhost")
        self.assertEqual(this_node.port, 9001)

    def test_get_this_node_raises_if_not_found(self):
        """get_this_node should raise ValueError if node_id not in cluster."""
        config = RaftClusterConfig(node_id="node-999", nodes=self.nodes)

        with self.assertRaises(ValueError) as context:
            config.get_this_node()

        self.assertIn("node-999", str(context.exception))
        self.assertIn("not found", str(context.exception))

    def test_majority_size_for_three_nodes(self):
        """3-node cluster should have majority size of 2."""
        self.assertEqual(self.config.majority_size, 2)

    def test_majority_size_for_five_nodes(self):
        """5-node cluster should have majority size of 3."""
        nodes = [
            RaftNodeConfig(node_id=f"node-{i}", host="localhost", port=9000 + i)
            for i in range(1, 6)
        ]
        config = RaftClusterConfig(node_id="node-1", nodes=nodes)

        self.assertEqual(config.majority_size, 3)

    def test_majority_size_for_one_node(self):
        """1-node cluster should have majority size of 1."""
        nodes = [RaftNodeConfig(node_id="node-1", host="localhost", port=9001)]
        config = RaftClusterConfig(node_id="node-1", nodes=nodes)

        self.assertEqual(config.majority_size, 1)


class TestCreateClusterConfigFromEnv(unittest.TestCase):
    """Test create_cluster_config_from_env function."""

    def test_requires_raft_node_id(self):
        """Should raise ValueError if RAFT_NODE_ID is not set."""
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError) as context:
                create_cluster_config_from_env()

            self.assertIn("RAFT_NODE_ID", str(context.exception))
            self.assertIn("required", str(context.exception))

    def test_uses_default_3_node_cluster(self):
        """Should create default 3-node localhost cluster if RAFT_NODES not set."""
        with patch.dict(os.environ, {"RAFT_NODE_ID": "node-1"}, clear=True):
            config = create_cluster_config_from_env()

            self.assertEqual(config.node_id, "node-1")
            self.assertEqual(len(config.nodes), 3)

            # Check default nodes
            node_map = {node.node_id: node for node in config.nodes}
            self.assertIn("node-1", node_map)
            self.assertIn("node-2", node_map)
            self.assertIn("node-3", node_map)

            self.assertEqual(node_map["node-1"].host, "localhost")
            self.assertEqual(node_map["node-1"].port, 9001)
            self.assertEqual(node_map["node-2"].port, 9002)
            self.assertEqual(node_map["node-3"].port, 9003)

    def test_parses_raft_nodes_correctly(self):
        """Should parse RAFT_NODES environment variable correctly."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "node-2",
                "RAFT_NODES": "node-1@host1:9001,node-2@host2:9002,node-3@host3:9003",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            self.assertEqual(config.node_id, "node-2")
            self.assertEqual(len(config.nodes), 3)

            node_map = {node.node_id: node for node in config.nodes}
            self.assertEqual(node_map["node-1"].host, "host1")
            self.assertEqual(node_map["node-1"].port, 9001)
            self.assertEqual(node_map["node-2"].host, "host2")
            self.assertEqual(node_map["node-2"].port, 9002)
            self.assertEqual(node_map["node-3"].host, "host3")
            self.assertEqual(node_map["node-3"].port, 9003)

    def test_parses_n_node_cluster(self):
        """Should support N nodes (not just 3)."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "node-5",
                "RAFT_NODES": "node-1@h1:9001,node-2@h2:9002,node-3@h3:9003,node-4@h4:9004,node-5@h5:9005",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            self.assertEqual(config.node_id, "node-5")
            self.assertEqual(len(config.nodes), 5)
            self.assertEqual(config.majority_size, 3)

    def test_handles_whitespace_in_raft_nodes(self):
        """Should handle whitespace around node specifications."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "node-1",
                "RAFT_NODES": " node-1@localhost:9001 , node-2@localhost:9002 , node-3@localhost:9003 ",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            self.assertEqual(len(config.nodes), 3)

    def test_raises_if_node_id_not_in_cluster(self):
        """Should raise ValueError if RAFT_NODE_ID not found in RAFT_NODES."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "node-999",
                "RAFT_NODES": "node-1@localhost:9001,node-2@localhost:9002",
            },
            clear=True,
        ):
            with self.assertRaises(ValueError) as context:
                create_cluster_config_from_env()

            self.assertIn("node-999", str(context.exception))
            self.assertIn("not found", str(context.exception))

    def test_raises_on_invalid_format_missing_at(self):
        """Should raise ValueError if node spec missing @ or = separator."""
        with patch.dict(
            os.environ,
            {"RAFT_NODE_ID": "node-1", "RAFT_NODES": "node-1:localhost:9001"},
            clear=True,
        ):
            with self.assertRaises(ValueError) as context:
                create_cluster_config_from_env()

            self.assertIn("Invalid node format", str(context.exception))

    def test_raises_on_invalid_format_missing_colon(self):
        """Should raise ValueError if node spec missing : separator."""
        with patch.dict(
            os.environ,
            {"RAFT_NODE_ID": "node-1", "RAFT_NODES": "node-1@localhost9001"},
            clear=True,
        ):
            with self.assertRaises(ValueError) as context:
                create_cluster_config_from_env()

            self.assertIn("Invalid node format", str(context.exception))

    def test_raises_on_invalid_port(self):
        """Should raise ValueError if port is not a valid integer."""
        with patch.dict(
            os.environ,
            {"RAFT_NODE_ID": "node-1", "RAFT_NODES": "node-1@localhost:abc"},
            clear=True,
        ):
            with self.assertRaises(ValueError) as context:
                create_cluster_config_from_env()

            self.assertIn("Invalid node format", str(context.exception))

    def test_raises_on_empty_raft_nodes(self):
        """Should raise ValueError if RAFT_NODES is empty or only whitespace."""
        with patch.dict(
            os.environ, {"RAFT_NODE_ID": "node-1", "RAFT_NODES": "  ,  ,  "}, clear=True
        ):
            with self.assertRaises(ValueError) as context:
                create_cluster_config_from_env()

            self.assertIn("at least one node", str(context.exception))

    def test_uses_custom_timeout_values(self):
        """Should use custom timeout values from environment variables."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "node-1",
                "RAFT_ELECTION_TIMEOUT_MIN_MS": "200",
                "RAFT_ELECTION_TIMEOUT_MAX_MS": "400",
                "RAFT_HEARTBEAT_INTERVAL_MS": "75",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            self.assertEqual(config.election_timeout_min_ms, 200)
            self.assertEqual(config.election_timeout_max_ms, 400)
            self.assertEqual(config.heartbeat_interval_ms, 75)

    def test_parses_raft_peers_format(self):
        """Should parse RAFT_PEERS with = separator (Kubernetes format)."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "vectordb-raft-0",
                "RAFT_PEERS": "vectordb-raft-0=vectordb-raft-0.headless:7000,vectordb-raft-1=vectordb-raft-1.headless:7000,vectordb-raft-2=vectordb-raft-2.headless:7000",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            self.assertEqual(config.node_id, "vectordb-raft-0")
            self.assertEqual(len(config.nodes), 3)

            node_map = {node.node_id: node for node in config.nodes}
            self.assertEqual(node_map["vectordb-raft-0"].host, "vectordb-raft-0.headless")
            self.assertEqual(node_map["vectordb-raft-0"].port, 7000)
            self.assertEqual(node_map["vectordb-raft-1"].host, "vectordb-raft-1.headless")
            self.assertEqual(node_map["vectordb-raft-1"].port, 7000)
            self.assertEqual(node_map["vectordb-raft-2"].host, "vectordb-raft-2.headless")
            self.assertEqual(node_map["vectordb-raft-2"].port, 7000)

    def test_raft_peers_takes_precedence_over_raft_nodes(self):
        """RAFT_PEERS should be used if both RAFT_PEERS and RAFT_NODES are set."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "new-node-1",
                "RAFT_PEERS": "new-node-1=host1:8000,new-node-2=host2:8000",
                "RAFT_NODES": "old-node-1@host1:9001,old-node-2@host2:9002",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            # Should use RAFT_PEERS, not RAFT_NODES
            self.assertEqual(len(config.nodes), 2)
            node_map = {node.node_id: node for node in config.nodes}
            self.assertIn("new-node-1", node_map)
            self.assertIn("new-node-2", node_map)
            self.assertNotIn("old-node-1", node_map)
            self.assertNotIn("old-node-2", node_map)
            self.assertEqual(node_map["new-node-1"].port, 8000)

    def test_supports_mixed_separators_in_different_specs(self):
        """Should support both = and @ separators in same RAFT_PEERS string."""
        with patch.dict(
            os.environ,
            {
                "RAFT_NODE_ID": "node-1",
                "RAFT_PEERS": "node-1=host1:8000,node-2@host2:9000",
            },
            clear=True,
        ):
            config = create_cluster_config_from_env()

            self.assertEqual(len(config.nodes), 2)
            node_map = {node.node_id: node for node in config.nodes}
            self.assertEqual(node_map["node-1"].port, 8000)
            self.assertEqual(node_map["node-2"].port, 9000)


if __name__ == "__main__":
    unittest.main()
