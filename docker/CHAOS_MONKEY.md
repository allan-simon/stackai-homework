# Chaos Monkey for Vector DB Cluster

## What is Chaos Monkey?

A service that randomly disrupts vectordb nodes in the Raft cluster to demonstrate real-time resilience. It's safe by design - never takes down the majority (max 1 node at a time in our 3-node cluster).

## How It Works

```
1. Wait 30s for cluster to stabilize
2. Pick a random vectordb node (node-1, node-2, or node-3)
3. Stop the container (CHAOS!)
4. Wait 15s (cluster should maintain quorum with remaining 2 nodes)
5. Restart the container (node rejoins cluster)
6. Wait 30-120s (random interval)
7. Repeat from step 2
```

## What You'll See

### During a Chaos Event:

1. **Chaos Monkey logs:**
   ```
   [2025-12-16 10:00:00] [CHAOS] 🐒 CHAOS EVENT: Stopping vectordb-node-2
   [2025-12-16 10:00:01] [CHAOS] ✅ Stopped vectordb-node-2
   [2025-12-16 10:00:01] [INFO] ⏳ Waiting 15s (cluster should maintain quorum)
   ```

2. **Raft cluster behavior:**
   - Remaining nodes detect the failure (missed heartbeats)
   - If stopped node was leader → new election → new leader elected
   - If stopped node was follower → leader continues serving requests
   - System stays available! ✅

3. **Recovery:**
   ```
   [2025-12-16 10:00:16] [CHAOS] 🔄 Restarting vectordb-node-2
   [2025-12-16 10:00:17] [CHAOS] ✅ Restarted vectordb-node-2 (node will rejoin cluster)
   [2025-12-16 10:00:17] [INFO] 😴 Next chaos event in 87s
   ```

4. **Node rejoins:**
   - Restarted node becomes follower
   - Catches up on missed log entries via replication
   - Cluster back to full strength

## Usage

### Start Full Demo with Chaos Monkey:
```bash
docker-compose -f docker/docker-compose.full-demo.yml up
```

### Watch Chaos Monkey in Action:
```bash
# In a separate terminal
docker logs -f chaos-monkey
```

### Disable Chaos Monkey:
```bash
CHAOS_ENABLED=false docker-compose -f docker/docker-compose.full-demo.yml up
```

### Configure Chaos Behavior:
```bash
# More aggressive chaos (every 10-30s, 30s disruption)
CHAOS_MIN_INTERVAL=10 \
CHAOS_MAX_INTERVAL=30 \
CHAOS_DISRUPTION_DURATION=30 \
docker-compose -f docker/docker-compose.full-demo.yml up

# Gentle chaos (every 2-5 minutes, 5s disruption)
CHAOS_MIN_INTERVAL=120 \
CHAOS_MAX_INTERVAL=300 \
CHAOS_DISRUPTION_DURATION=5 \
docker-compose -f docker/docker-compose.full-demo.yml up
```

## Configuration Options

| Variable | Default | Description |
|----------|---------|-------------|
| `CHAOS_ENABLED` | `true` | Enable/disable chaos monkey |
| `CHAOS_TARGETS` | `vectordb-node-1,vectordb-node-2,vectordb-node-3` | Which containers to disrupt |
| `CHAOS_MIN_INTERVAL` | `30` | Min seconds between chaos events |
| `CHAOS_MAX_INTERVAL` | `120` | Max seconds between chaos events |
| `CHAOS_DISRUPTION_DURATION` | `15` | How long to keep node down (seconds) |

## Safety Guarantees

1. **Never breaks quorum:** Only stops 1 node at a time (2/3 remain = majority)
2. **Automatic recovery:** Always restarts nodes after disruption
3. **Graceful shutdown:** Gives containers 5s to stop cleanly
4. **Error handling:** Logs errors and continues (doesn't crash demo)
5. **Checks before chaos:** Verifies at least 2 nodes running before stopping one

## Observability

### Monitor Raft Status During Chaos:
```bash
# Check cluster status
curl http://localhost:8001/raft/status | jq

# Watch for leader changes
watch -n 1 'curl -s http://localhost:8001/raft/status | jq ".leader_id, .state"'
```

### Expected Raft Behavior:

**Before chaos:**
```json
{
  "node_id": "node-1",
  "state": "leader",
  "term": 1,
  "leader_id": "node-1",
  "commit_index": 42
}
```

**During chaos (if leader was stopped):**
```json
{
  "node_id": "node-2",
  "state": "leader",  // New leader elected!
  "term": 2,          // Term increased
  "leader_id": "node-2",
  "commit_index": 42
}
```

**After recovery:**
```json
// Original node rejoined as follower
{
  "node_id": "node-1",
  "state": "follower",  // Rejoined cluster
  "term": 2,
  "leader_id": "node-2",  // Following new leader
  "commit_index": 42
}
```

## Demo Script

Want to show off the resilience? Follow this script:

1. **Start the demo:**
   ```bash
   docker-compose -f docker/docker-compose.full-demo.yml up
   ```

2. **Open the frontend:** http://localhost:3000

3. **Create a library and upload documents** (so there's data in the system)

4. **Start monitoring in separate terminals:**
   ```bash
   # Terminal 1: Chaos monkey logs
   docker logs -f chaos-monkey

   # Terminal 2: Raft status
   watch -n 1 'curl -s http://localhost:8001/raft/status | jq ".leader_id, .state"'

   # Terminal 3: Container status
   watch -n 1 'docker ps | grep vectordb-node'
   ```

5. **Wait for chaos to strike** (30-120s)

6. **Observe:**
   - Chaos monkey stops a node
   - If leader stopped → new election → new leader
   - Frontend/API stays available!
   - Node restarts and rejoins

7. **Run a query during chaos** to prove system is still working

## Chaos Engineering Principles

This chaos monkey demonstrates:

1. **Fault injection:** Randomly stopping services
2. **Blast radius control:** Never stops majority (safe by design)
3. **Observability:** Clear logs showing what's happening
4. **Automatic recovery:** System self-heals
5. **Continuous verification:** System keeps serving requests during chaos

## Relationship to Chaos Tests

- **Chaos tests (`tests/chaos/`):** Automated tests that simulate failures
- **Chaos monkey:** Live demonstration of resilience for humans to watch

Both validate the same resilience patterns, but serve different purposes:
- Tests: CI/CD validation, regression detection
- Monkey: Demo, education, real-world confidence

## Troubleshooting

### Chaos monkey logs say "Not enough running containers"
- One or more nodes already stopped
- Wait for them to restart naturally
- Check `docker ps` to verify node status

### Nodes not restarting
- Check Docker logs: `docker logs vectordb-node-1`
- Restart manually: `docker restart vectordb-node-1`
- Restart all: `docker-compose -f docker/docker-compose.full-demo.yml restart`

### Too much chaos / too little chaos
- Adjust `CHAOS_MIN_INTERVAL`, `CHAOS_MAX_INTERVAL`, `CHAOS_DISRUPTION_DURATION`
- Or disable entirely: `CHAOS_ENABLED=false`

## Fun Experiments

1. **Aggressive chaos:** Set intervals to 5-10s and watch cluster handle rapid failures
2. **Long disruptions:** Set duration to 60s and verify cluster stays healthy
3. **Manual chaos:** `docker stop vectordb-node-1` yourself and watch recovery
4. **Simulate network partition:** Use `docker network disconnect` (advanced!)

Enjoy watching your Raft cluster handle chaos like a champ! 🐒🎯
