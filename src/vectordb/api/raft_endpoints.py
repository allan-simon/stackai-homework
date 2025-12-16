"""FastAPI endpoints for Raft consensus RPCs.

These endpoints handle inter-node Raft communication (RequestVote, AppendEntries).
They are called by other Raft nodes in the cluster, not by external clients.
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/raft", tags=["raft"])


def get_raft_node(request: Request) -> Any:
    """Dependency to get the Raft node from app.state.

    Follows FastAPI best practice of using app.state for application-level state.
    """
    raft_node = getattr(request.app.state, "raft_node", None)
    if raft_node is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Raft node not initialized",
        )
    return raft_node


# ============================================================================
# Pydantic schemas for RPC requests/responses
# ============================================================================


class RequestVoteRequestSchema(BaseModel):
    """Schema for RequestVote RPC request."""

    term: int
    candidate_id: str
    last_log_index: int
    last_log_term: int


class RequestVoteResponseSchema(BaseModel):
    """Schema for RequestVote RPC response."""

    term: int
    vote_granted: bool


class AppendEntriesRequestSchema(BaseModel):
    """Schema for AppendEntries RPC request."""

    term: int
    leader_id: str
    prev_log_index: int
    prev_log_term: int
    entries: list[dict[str, Any]]  # List of log entries
    leader_commit: int


class AppendEntriesResponseSchema(BaseModel):
    """Schema for AppendEntries RPC response."""

    term: int
    success: bool
    match_index: int = 0


# ============================================================================
# RPC Endpoints
# ============================================================================


@router.post("/request_vote", response_model=RequestVoteResponseSchema)
async def request_vote(
    vote_request: RequestVoteRequestSchema,
    request: Request,
) -> RequestVoteResponseSchema:
    """Handle RequestVote RPC from a candidate node.

    This endpoint is called by candidate nodes during leader election
    to request votes from other nodes in the cluster.

    Args:
        vote_request: RequestVote parameters (term, candidate_id, log info)
        request: FastAPI Request (for accessing app.state)

    Returns:
        RequestVoteResponse with current term and vote decision
    """
    raft_node = get_raft_node(request)

    logger.debug(
        f"Received RequestVote from {vote_request.candidate_id} "
        f"(term={vote_request.term}, last_log=({vote_request.last_log_term},{vote_request.last_log_index}))"
    )

    # Call Raft node's vote handler
    current_term, vote_granted = await raft_node.handle_request_vote(
        term=vote_request.term,
        candidate_id=vote_request.candidate_id,
        last_log_index=vote_request.last_log_index,
        last_log_term=vote_request.last_log_term,
    )

    return RequestVoteResponseSchema(
        term=current_term,
        vote_granted=vote_granted,
    )


@router.post("/append_entries", response_model=AppendEntriesResponseSchema)
async def append_entries(
    entries_request: AppendEntriesRequestSchema,
    request: Request,
) -> AppendEntriesResponseSchema:
    """Handle AppendEntries RPC from the leader node.

    This endpoint is called by the leader for:
    1. Heartbeats (empty entries list)
    2. Log replication (non-empty entries list)

    Args:
        entries_request: AppendEntries parameters (term, leader_id, entries, etc.)
        request: FastAPI Request (for accessing app.state)

    Returns:
        AppendEntriesResponse with success status
    """
    raft_node = get_raft_node(request)

    logger.debug(
        f"Received AppendEntries from {entries_request.leader_id} "
        f"(term={entries_request.term}, prev_log=({entries_request.prev_log_term},{entries_request.prev_log_index}), "
        f"entries={len(entries_request.entries)})"
    )

    # Call Raft node's AppendEntries handler
    current_term, success, match_index = await raft_node.handle_append_entries(
        term=entries_request.term,
        leader_id=entries_request.leader_id,
        prev_log_index=entries_request.prev_log_index,
        prev_log_term=entries_request.prev_log_term,
        entries=entries_request.entries,
        leader_commit=entries_request.leader_commit,
    )

    return AppendEntriesResponseSchema(
        term=current_term,
        success=success,
        match_index=match_index,
    )


@router.get("/status")
async def get_raft_status(request: Request) -> dict[str, Any]:
    """Get current Raft node status (for debugging/monitoring).

    Args:
        request: FastAPI Request (for accessing app.state)

    Returns:
        Dictionary with node state, term, and leader info
    """
    raft_node = get_raft_node(request)

    return {
        "node_id": raft_node.node_id,
        "state": (await raft_node.get_state()).value,
        "term": await raft_node.get_term(),
        "leader_id": await raft_node.get_leader_id(),
        "is_leader": await raft_node.is_leader(),
    }
