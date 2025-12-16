# Chaos Testing Suite

This directory contains chaos engineering tests that validate the system's resilience to various failure scenarios.

## Overview

Chaos tests simulate real-world failures to ensure the distributed system can:
- Handle service disruptions gracefully
- Recover from crashes and network partitions
- Maintain data consistency under adverse conditions
- Retry failed operations appropriately

## Test Categories

### 1. **Cohere API Failures** (`test_cohere_api_failures.py`)

Tests external API failure handling:
- ✅ Timeout handling with exponential backoff
- ✅ Rate limiting (429) response handling
- ✅ Service unavailable (503) handling
- ✅ Workflow retries on embedding failures
- ✅ Graceful degradation when reranking fails
- ✅ Batch operations with partial failures

**Key Scenarios:**
```python
# Cohere API times out, retries succeed
test_embedding_service_retries_on_timeout()

# Rate limited, backs off exponentially
test_embedding_api_rate_limit_with_backoff()

# RAG workflow handles embedding failures
test_rag_workflow_retries_on_embedding_failure()
```

### 2. **Network Partitions** (`test_network_partition.py`)

Tests Raft cluster behavior during network splits:
- ✅ 2-1 partition (majority continues, minority blocks)
- ✅ Leader isolation triggers re-election
- ✅ Partition healing and log resync
- ✅ Split-brain prevention
- ✅ Minority rejects writes (safety)
- ✅ Cascading partitions

**Key Scenarios:**
```python
# Majority partition continues operating
test_raft_survives_2_1_partition()

# Leader isolated, new election occurs
test_leader_isolated_triggers_new_election()

# Only one leader across entire cluster
test_no_split_brain_during_partition()
```

### 3. **Cascading Failures** (`test_cascading_failures.py`)

Tests system behavior under multiple simultaneous failures:
- ✅ Leader crash during high write load
- ✅ Follower crash during replication
- ✅ Multiple concurrent node failures
- ✅ Rapid successive leader failures
- ✅ Write flood + node failure
- ✅ All nodes restart simultaneously

**Key Scenarios:**
```python
# Leader crashes while processing 50 concurrent writes
test_leader_crash_during_concurrent_writes()

# 2 of 3 nodes crash (lose quorum)
test_multiple_simultaneous_node_failures()

# Continuous write load during node failures
test_write_flood_plus_node_failure()
```

### 4. **Database Corruption** (`test_database_corruption.py`)

Tests recovery from storage-level failures:
- ✅ SQLite corruption detection
- ✅ Index-state mismatch after crash
- ✅ Incomplete writes (power loss)
- ✅ Log compaction failures
- ✅ Disk space exhaustion
- ✅ Raft log divergence repair
- ✅ Snapshot corruption recovery
- ✅ Consistent reads during write failures

**Key Scenarios:**
```python
# Database file corrupted
test_detect_database_corruption()

# Crash after DB commit but before index update
test_index_state_mismatch_after_crash()

# Follower has divergent log, gets repaired
test_raft_log_divergence_repair()
```

### 5. **Temporal Workflow Failures** (`test_temporal_failures.py`)

Tests workflow resilience to activity and server failures:
- ✅ Activity failure with automatic retries
- ✅ Cascading activity failures
- ✅ Non-retryable errors (immediate failure)
- ✅ Activity timeouts
- ✅ Max retries exhausted
- ✅ Intermittent network failures

**Key Scenarios:**
```python
# Activity fails 2 times, succeeds on 3rd
test_workflow_survives_activity_failures()

# Multiple activities fail in sequence
test_cascading_activity_failures()

# Activity times out, gets retried
test_activity_timeout_handling()
```

## Infrastructure

### Fixtures (`conftest.py`)

Provides fault injection utilities:
```python
# Network partition simulation
inject_network_partition()

# Cohere API failure simulation
inject_cohere_api_failure(failure_type="timeout", failure_count=2)

# Temporal failure simulation
inject_temporal_failure(duration=5.0)

# Chaos cluster manager
chaos_manager(cluster).kill_node("node-1")
```

### Utilities

- `ChaosClusterManager`: Kill/restart nodes, create partitions
- `wait_for_condition()`: Event-based waiting (no arbitrary sleeps)
- Mock RPC clients for network failure simulation

## Running Tests

### Run All Chaos Tests
```bash
pytest tests/chaos/ -v
```

### Run Specific Category
```bash
# Cohere API failures
pytest tests/chaos/test_cohere_api_failures.py -v

# Network partitions
pytest tests/chaos/test_network_partition.py -v

# Cascading failures
pytest tests/chaos/test_cascading_failures.py -v

# Database corruption
pytest tests/chaos/test_database_corruption.py -v

# Temporal failures
pytest tests/chaos/test_temporal_failures.py -v
```

### Run Single Test
```bash
pytest tests/chaos/test_cohere_api_failures.py::test_embedding_service_retries_on_timeout -v
```

### Run with Output
```bash
pytest tests/chaos/ -v -s
```

## Expected Results

### What Success Looks Like

✅ **Most tests should pass initially** - they verify existing resilience mechanisms work

✅ **Some tests may reveal gaps** - this is valuable! They show where to improve

✅ **Tests are deterministic** - use event-based waiting, not arbitrary sleeps

✅ **Tests run quickly** - chaos tests complete in 1-5 seconds each

### Interpreting Failures

If a chaos test fails, it means:
1. **System doesn't handle that failure mode yet** → Add resilience
2. **Retry policy is insufficient** → Tune retry parameters
3. **Error handling is missing** → Add try/catch and recovery
4. **Test assumption is wrong** → Verify test expectations

## Design Principles

### 1. **Realistic Failures**
Tests simulate actual production failure modes:
- Network timeouts and partitions
- API rate limits and unavailability
- Node crashes and restarts
- Database corruption

### 2. **Deterministic Testing**
- Event-based waiting (not arbitrary sleeps)
- Controlled failure injection
- Reproducible scenarios

### 3. **Safety Properties**
Tests verify critical guarantees:
- No data loss on committed writes
- No split-brain (multiple leaders)
- Consistent state across replicas
- Graceful degradation under load

### 4. **Fast Feedback**
- Short timeouts (1-5 seconds per test)
- Parallel test execution
- Clear failure messages

## Test Patterns

### Pattern 1: Flaky External Service
```python
call_count = {"count": 0}

async def flaky_api(*args, **kwargs):
    call_count["count"] += 1
    if call_count["count"] < 3:
        raise httpx.TimeoutException("Timeout")
    return {"data": "success"}

with patch("httpx.AsyncClient.post", side_effect=flaky_api):
    result = await service.call_api()
    assert call_count["count"] == 3  # Retried
```

### Pattern 2: Node Failure
```python
async with RaftTestCluster(3) as cluster:
    leader = cluster.leader
    await leader.stop()  # Kill leader

    await asyncio.sleep(0.5)  # Wait for re-election
    new_leader = cluster.leader  # New leader elected
    assert new_leader.node_id != leader.node_id
```

### Pattern 3: Concurrent Failures
```python
# Start 100 concurrent writes
tasks = [cluster.write(...) for i in range(100)]

# Chaos: Kill node mid-operation
await asyncio.sleep(0.05)
await cluster.nodes[1].stop()

# Gather results (some succeed, some fail)
results = await asyncio.gather(*tasks, return_exceptions=True)
```

## Future Enhancements

### Planned Tests
- [ ] Clock skew between nodes
- [ ] Memory pressure and OOM
- [ ] CPU throttling under load
- [ ] Long-running workflow interruption
- [ ] Follower read consistency
- [ ] Dynamic membership changes

### Infrastructure Improvements
- [ ] Chaos test orchestration (kill random nodes)
- [ ] Performance profiling during chaos
- [ ] Chaos monkey (continuous failure injection)
- [ ] Grafana dashboard for chaos test metrics

## Contributing

When adding new chaos tests:
1. **Document the failure scenario** - What breaks? Why?
2. **Define expected behavior** - What should happen?
3. **Use existing patterns** - Fixtures, event-based waiting
4. **Keep tests fast** - Under 5 seconds
5. **Add to this README** - Document the new test

## References

- [Chaos Engineering Principles](https://principlesofchaos.org/)
- [Raft Consensus Algorithm](https://raft.github.io/)
- [Temporal Retry Policies](https://docs.temporal.io/activities#retries)
- [Testing Distributed Systems](https://asatarin.github.io/testing-distributed-systems/)
