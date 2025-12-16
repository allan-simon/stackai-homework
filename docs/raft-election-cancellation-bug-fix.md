# Fixing a Raft Election Bug: Task Cancellation in Asyncio

**Allan Simon**

---

## TL;DR

Found and fixed a bug where Raft leader elections were getting cancelled prematurely due to asyncio task cancellation propagation. Changed one line from `await self._start_election()` to `asyncio.create_task(self._start_election())`. Elections now complete successfully and the cluster elects leaders as expected.

---

## The Problem

The Raft cluster wasn't electing leaders - elections would start but immediately abort. Terms were incrementing rapidly (hit 100+ within a minute), which told me elections were failing fast and restarting.

## Investigation

Took the standard approach for this kind of issue:

**1. Ruled out the obvious stuff**
- Checked network connectivity → worked fine (manual curl returned in 37ms)
- Tested httpx in isolation → no issues
- Tried concurrent requests → all succeeded

So it wasn't the network or HTTP layer.

**2. Looked at the event loop**
- Enabled asyncio debug mode and aiodebug
- No slow callbacks, no blocking operations
- Event loop was healthy

So it wasn't an event loop problem.

**3. Added task tracing**
- Logged task IDs to see what elections were doing
- Added exception handlers to catch cancellation

Found it: `"Election CANCELLED by asyncio"`

Elections were being cancelled right after they started. Once you see that, the rest is straightforward.

## Root Cause

Classic asyncio gotcha - the election timer code was doing this:

```python
async def _on_election_timeout(self):
    await self._become_candidate()
    await self._start_election()  # Problem: directly awaited
```

When something triggered a timer reset (like receiving a RequestVote from another node), it would cancel the timer task:

```python
def _reset_election_timer(self):
    if self._election_timer:
        self._election_timer.cancel()  # Cancels the whole chain
```

The cancellation propagated: timer → `_on_election_timeout()` → `_start_election()` → HTTP client.

In Raft, receiving messages from other candidates triggers timer resets, so during startup when all nodes start elections simultaneously, they'd all cancel each other's elections. Cascade effect.

## The Fix

Changed the election launch from awaited to fire-and-forget:

```python
async def _on_election_timeout(self):
    await self._become_candidate()
    asyncio.create_task(self._start_election())  # Fixed: independent task
```

Now elections run independently and don't get cancelled when timers reset.

## Results

Before:
- 0 successful elections
- Terms incrementing continuously (1 → 107 in minutes)
- No leader ever elected

After:
- Elections complete in ~500ms
- Leader elected successfully
- Proper Raft behavior (vote counting, leader transitions, etc.)

Verified in 3-node Docker cluster with election timeout 3-5s and 500ms heartbeats.

## Why This Matters

**Async/await gotcha**: When you cancel a task that's awaiting something, the cancellation propagates down the entire call stack. If you want long-running operations to survive cancellations, use `create_task()` instead of `await`.

**Distributed systems consideration**: State transitions in consensus protocols often have side effects (like timer resets). When implementing these, think about what happens when multiple nodes hit the same state transition simultaneously.

Pretty standard stuff once you know what to look for.

---

## Technical Details (for the curious)

**Modified File**: `src/vectordb/clustering/raft_node.py`
**Lines Changed**: 3
**Complexity**: Low (one-line functional change)

**Testing**: Validated in Docker Compose environment with 3 nodes. Observed correct Raft behavior including:
- Successful vote collection
- Leader election with majority (2/3 votes)
- Graceful leader stepping down when discovering higher terms
- Stable leadership maintenance

**Alternative approaches considered**:
- `asyncio.shield()` - but that just masks the problem
- State flags to track active elections - adds unnecessary complexity

The `create_task()` approach is cleaner and more idiomatic.

---

**Status**: ✅ Fixed and validated

Pretty straightforward once you trace through the task lifecycle. These asyncio cancellation issues come up occasionally in distributed systems where you have timers and long-running operations interacting.
