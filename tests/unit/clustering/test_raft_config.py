"""Unit tests for Raft cluster configuration."""

import unittest

from vectordb.clustering import RaftClusterConfig, RaftNodeConfig, create_cluster_config_from_env
from vectordb.config import Settings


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
        """Should raise ValueError if raft_node_id is not set."""
        settings = Settings(raft_node_id=None)
        with self.assertRaises(ValueError) as context:
            create_cluster_config_from_env(settings)

        self.assertIn("raft_node_id", str(context.exception))
        self.assertIn("required", str(context.exception))

    def test_uses_default_3_node_cluster(self):
        """Should create default 3-node localhost cluster if raft_peers/raft_nodes uses defaults."""
        settings = Settings(raft_node_id="node-1")
        config = create_cluster_config_from_env(settings)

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
        """Should parse raft_nodes setting correctly."""
        settings = Settings(
            raft_node_id="node-2",
            raft_nodes="node-1@host1:9001,node-2@host2:9002,node-3@host3:9003",
        )
        config = create_cluster_config_from_env(settings)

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
        settings = Settings(
            raft_node_id="node-5",
            raft_nodes="node-1@h1:9001,node-2@h2:9002,node-3@h3:9003,node-4@h4:9004,node-5@h5:9005",
        )
        config = create_cluster_config_from_env(settings)

        self.assertEqual(config.node_id, "node-5")
        self.assertEqual(len(config.nodes), 5)
        self.assertEqual(config.majority_size, 3)

    def test_handles_whitespace_in_raft_nodes(self):
        """Should handle whitespace around node specifications."""
        settings = Settings(
            raft_node_id="node-1",
            raft_nodes=" node-1@localhost:9001 , node-2@localhost:9002 , node-3@localhost:9003 ",
        )
        config = create_cluster_config_from_env(settings)

        self.assertEqual(len(config.nodes), 3)

    def test_raises_if_node_id_not_in_cluster(self):
        """Should raise ValueError if raft_node_id not found in raft_nodes."""
        settings = Settings(
            raft_node_id="node-999",
            raft_nodes="node-1@localhost:9001,node-2@localhost:9002",
        )
        with self.assertRaises(ValueError) as context:
            create_cluster_config_from_env(settings)

        self.assertIn("node-999", str(context.exception))
        self.assertIn("not found", str(context.exception))

    def test_raises_on_invalid_format_missing_at(self):
        """Should raise ValueError if node spec missing @ or = separator."""
        settings = Settings(raft_node_id="node-1", raft_nodes="node-1:localhost:9001")
        with self.assertRaises(ValueError) as context:
            create_cluster_config_from_env(settings)

        self.assertIn("Invalid node format", str(context.exception))

    def test_raises_on_invalid_format_missing_colon(self):
        """Should raise ValueError if node spec missing : separator."""
        settings = Settings(raft_node_id="node-1", raft_nodes="node-1@localhost9001")
        with self.assertRaises(ValueError) as context:
            create_cluster_config_from_env(settings)

        self.assertIn("Invalid node format", str(context.exception))

    def test_raises_on_invalid_port(self):
        """Should raise ValueError if port is not a valid integer."""
        settings = Settings(raft_node_id="node-1", raft_nodes="node-1@localhost:abc")
        with self.assertRaises(ValueError) as context:
            create_cluster_config_from_env(settings)

        self.assertIn("Invalid node format", str(context.exception))

    def test_raises_on_empty_raft_nodes(self):
        """Should raise ValueError if raft_nodes is empty or only whitespace."""
        settings = Settings(raft_node_id="node-1", raft_nodes="  ,  ,  ")
        with self.assertRaises(ValueError) as context:
            create_cluster_config_from_env(settings)

        self.assertIn("at least one node", str(context.exception))

    def test_uses_custom_timeout_values(self):
        """Should use custom timeout values from settings."""
        settings = Settings(
            raft_node_id="node-1",
            raft_election_timeout_min_ms=200,
            raft_election_timeout_max_ms=400,
            raft_heartbeat_interval_ms=75,
        )
        config = create_cluster_config_from_env(settings)

        self.assertEqual(config.election_timeout_min_ms, 200)
        self.assertEqual(config.election_timeout_max_ms, 400)
        self.assertEqual(config.heartbeat_interval_ms, 75)

    def test_parses_raft_peers_format(self):
        """Should parse raft_peers with = separator (Kubernetes format)."""
        settings = Settings(
            raft_node_id="vectordb-raft-0",
            raft_peers="vectordb-raft-0=vectordb-raft-0.headless:7000,vectordb-raft-1=vectordb-raft-1.headless:7000,vectordb-raft-2=vectordb-raft-2.headless:7000",
        )
        config = create_cluster_config_from_env(settings)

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
        """raft_peers should be used if both raft_peers and raft_nodes are set."""
        settings = Settings(
            raft_node_id="new-node-1",
            raft_peers="new-node-1=host1:8000,new-node-2=host2:8000",
            raft_nodes="old-node-1@host1:9001,old-node-2@host2:9002",
        )
        config = create_cluster_config_from_env(settings)

        # Should use raft_peers, not raft_nodes
        self.assertEqual(len(config.nodes), 2)
        node_map = {node.node_id: node for node in config.nodes}
        self.assertIn("new-node-1", node_map)
        self.assertIn("new-node-2", node_map)
        self.assertNotIn("old-node-1", node_map)
        self.assertNotIn("old-node-2", node_map)
        self.assertEqual(node_map["new-node-1"].port, 8000)

    def test_supports_mixed_separators_in_different_specs(self):
        """Should support both = and @ separators in same raft_peers string."""
        settings = Settings(
            raft_node_id="node-1",
            raft_peers="node-1=host1:8000,node-2@host2:9000",
        )
        config = create_cluster_config_from_env(settings)

        self.assertEqual(len(config.nodes), 2)
        node_map = {node.node_id: node for node in config.nodes}
        self.assertEqual(node_map["node-1"].port, 8000)
        self.assertEqual(node_map["node-2"].port, 9000)


if __name__ == "__main__":
    unittest.main()
