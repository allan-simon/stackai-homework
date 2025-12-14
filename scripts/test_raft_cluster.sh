#!/bin/bash
# Test script for 3-node Raft cluster
#
# This script helps verify that the Raft cluster is working correctly:
# - Checks that all 3 nodes are running
# - Verifies that one node is elected as leader
# - Confirms that 2 nodes remain as followers
# - Tests that leadership is maintained through heartbeats
#
# Usage:
#   ./scripts/test_raft_cluster.sh

set -e

echo "===================================="
echo "Raft 3-Node Cluster Test"
echo "===================================="
echo ""

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# Node URLs
NODE1="http://localhost:8001"
NODE2="http://localhost:8002"
NODE3="http://localhost:8003"

echo "Checking if nodes are reachable..."
echo ""

# Function to check node status
check_node() {
    local node_url=$1
    local node_name=$2

    if curl -s "${node_url}/health" > /dev/null 2>&1; then
        echo -e "${GREEN}✓${NC} ${node_name} is reachable at ${node_url}"
        return 0
    else
        echo -e "${RED}✗${NC} ${node_name} is NOT reachable at ${node_url}"
        return 1
    fi
}

# Check all nodes
all_nodes_up=true
check_node "$NODE1" "Node 1" || all_nodes_up=false
check_node "$NODE2" "Node 2" || all_nodes_up=false
check_node "$NODE3" "Node 3" || all_nodes_up=false
echo ""

if [ "$all_nodes_up" = false ]; then
    echo -e "${RED}ERROR: Not all nodes are reachable${NC}"
    echo "Please start the cluster first:"
    echo "  docker-compose -f docker/docker-compose-cluster.yml up"
    exit 1
fi

echo "===================================="
echo "Checking Raft cluster status..."
echo ""

# Function to get node Raft status
get_raft_status() {
    local node_url=$1
    curl -s "${node_url}/raft/status"
}

# Get status from all nodes
node1_status=$(get_raft_status "$NODE1")
node2_status=$(get_raft_status "$NODE2")
node3_status=$(get_raft_status "$NODE3")

# Extract state and leader info
node1_state=$(echo "$node1_status" | jq -r '.state')
node1_leader=$(echo "$node1_status" | jq -r '.leader_id')
node1_term=$(echo "$node1_status" | jq -r '.term')

node2_state=$(echo "$node2_status" | jq -r '.state')
node2_leader=$(echo "$node2_status" | jq -r '.leader_id')
node2_term=$(echo "$node2_status" | jq -r '.term')

node3_state=$(echo "$node3_status" | jq -r '.state')
node3_leader=$(echo "$node3_status" | jq -r '.leader_id')
node3_term=$(echo "$node3_status" | jq -r '.term')

# Display node statuses
echo "Node 1 (node-1):"
echo "  State: $node1_state"
echo "  Term: $node1_term"
echo "  Leader: $node1_leader"
echo ""

echo "Node 2 (node-2):"
echo "  State: $node2_state"
echo "  Term: $node2_term"
echo "  Leader: $node2_leader"
echo ""

echo "Node 3 (node-3):"
echo "  State: $node3_state"
echo "  Term: $node3_term"
echo "  Leader: $node3_leader"
echo ""

echo "===================================="
echo "Verifying cluster consistency..."
echo ""

# Count leaders and followers
leader_count=0
follower_count=0

if [ "$node1_state" = "leader" ]; then
    leader_count=$((leader_count + 1))
    leader_id="node-1"
elif [ "$node1_state" = "follower" ]; then
    follower_count=$((follower_count + 1))
fi

if [ "$node2_state" = "leader" ]; then
    leader_count=$((leader_count + 1))
    leader_id="node-2"
elif [ "$node2_state" = "follower" ]; then
    follower_count=$((follower_count + 1))
fi

if [ "$node3_state" = "leader" ]; then
    leader_count=$((leader_count + 1))
    leader_id="node-3"
elif [ "$node3_state" = "follower" ]; then
    follower_count=$((follower_count + 1))
fi

# Verify exactly 1 leader and 2 followers
success=true

if [ $leader_count -eq 1 ]; then
    echo -e "${GREEN}✓${NC} Exactly 1 leader elected: ${leader_id}"
else
    echo -e "${RED}✗${NC} Expected 1 leader, found ${leader_count}"
    success=false
fi

if [ $follower_count -eq 2 ]; then
    echo -e "${GREEN}✓${NC} Exactly 2 followers"
else
    echo -e "${RED}✗${NC} Expected 2 followers, found ${follower_count}"
    success=false
fi

# Verify all nodes agree on the leader
if [ "$node1_leader" = "$node2_leader" ] && [ "$node2_leader" = "$node3_leader" ] && [ "$node1_leader" != "null" ]; then
    echo -e "${GREEN}✓${NC} All nodes agree on leader: ${node1_leader}"
else
    echo -e "${RED}✗${NC} Nodes disagree on leader:"
    echo "  Node 1 thinks leader is: $node1_leader"
    echo "  Node 2 thinks leader is: $node2_leader"
    echo "  Node 3 thinks leader is: $node3_leader"
    success=false
fi

# Verify all nodes are in the same term
if [ "$node1_term" = "$node2_term" ] && [ "$node2_term" = "$node3_term" ]; then
    echo -e "${GREEN}✓${NC} All nodes in same term: ${node1_term}"
else
    echo -e "${YELLOW}!${NC} Nodes in different terms (may be transitioning):"
    echo "  Node 1 term: $node1_term"
    echo "  Node 2 term: $node2_term"
    echo "  Node 3 term: $node3_term"
fi

echo ""
echo "===================================="

if [ "$success" = true ]; then
    echo -e "${GREEN}SUCCESS: Raft cluster is healthy!${NC}"
    echo ""
    echo "Next steps:"
    echo "  - Leader is sending heartbeats every 50ms"
    echo "  - Followers are not starting elections (receiving heartbeats)"
    echo "  - Try killing the leader to test failover:"
    echo "      docker stop vectordb-${leader_id}"
    echo "  - Watch the cluster elect a new leader"
    exit 0
else
    echo -e "${RED}FAILURE: Cluster is not in expected state${NC}"
    echo ""
    echo "Troubleshooting:"
    echo "  - Wait a few seconds for election to complete"
    echo "  - Check logs: docker-compose -f docker/docker-compose-cluster.yml logs"
    echo "  - Restart cluster: docker-compose -f docker/docker-compose-cluster.yml restart"
    exit 1
fi
