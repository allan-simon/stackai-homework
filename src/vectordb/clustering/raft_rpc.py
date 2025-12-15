"""Raft RPC client for inter-node communication.

This module provides HTTP-based RPC communication between Raft nodes.
Uses simple HTTP POST requests for RequestVote and AppendEntries RPCs.
"""

import logging
from typing import Optional

import httpx

from vectordb.clustering.raft_state import (
    AppendEntriesRequest,
    AppendEntriesResponse,
    RequestVoteRequest,
    RequestVoteResponse,
)

logger = logging.getLogger(__name__)


class RaftRPCClient:
    """HTTP-based RPC client for Raft inter-node communication.

    Uses httpx for async HTTP requests to send Raft RPCs to peer nodes.
    Handles timeouts and network errors gracefully.
    """

    def __init__(self, timeout_seconds: float = 1.0):
        """Initialize RPC client.

        Args:
            timeout_seconds: Timeout for RPC calls (default 1 second)
        """
        self.timeout = timeout_seconds
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create async HTTP client."""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def close(self) -> None:
        """Close the HTTP client and release resources."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def send_request_vote(
        self, node_url: str, request: RequestVoteRequest
    ) -> Optional[RequestVoteResponse]:
        """Send RequestVote RPC to a peer node.

        Args:
            node_url: Target node's base URL (e.g., "http://localhost:9001")
            request: RequestVote request parameters

        Returns:
            RequestVoteResponse if successful, None if RPC failed
        """
        try:
            client = await self._get_client()
            response = await client.post(
                f"{node_url}/raft/request_vote",
                json={
                    "term": request.term,
                    "candidate_id": request.candidate_id,
                    "last_log_index": request.last_log_index,
                    "last_log_term": request.last_log_term,
                },
            )

            if response.status_code == 200:
                data = response.json()
                return RequestVoteResponse(
                    term=data["term"],
                    vote_granted=data["vote_granted"],
                )
            else:
                logger.warning(f"RequestVote RPC to {node_url} failed: HTTP {response.status_code}")
                return None

        except httpx.TimeoutException:
            logger.warning(f"RequestVote RPC to {node_url} timed out")
            return None
        except httpx.RequestError as e:
            logger.warning(f"RequestVote RPC to {node_url} failed: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error in RequestVote RPC to {node_url}: {e}")
            return None

    async def send_append_entries(
        self, node_url: str, request: AppendEntriesRequest
    ) -> Optional[AppendEntriesResponse]:
        """Send AppendEntries RPC to a peer node.

        Args:
            node_url: Target node's base URL (e.g., "http://localhost:9001")
            request: AppendEntries request parameters

        Returns:
            AppendEntriesResponse if successful, None if RPC failed
        """
        try:
            client = await self._get_client()
            response = await client.post(
                f"{node_url}/raft/append_entries",
                json={
                    "term": request.term,
                    "leader_id": request.leader_id,
                    "prev_log_index": request.prev_log_index,
                    "prev_log_term": request.prev_log_term,
                    "entries": [
                        {
                            "term": entry.term,
                            "index": entry.index,
                            "command": entry.command,
                            "command_type": entry.command_type,
                        }
                        for entry in request.entries
                    ],
                    "leader_commit": request.leader_commit,
                },
            )

            if response.status_code == 200:
                data = response.json()
                return AppendEntriesResponse(
                    term=data["term"],
                    success=data["success"],
                    match_index=data.get("match_index", 0),
                )
            else:
                logger.warning(
                    f"AppendEntries RPC to {node_url} failed: HTTP {response.status_code}"
                )
                return None

        except httpx.TimeoutException:
            logger.warning(f"AppendEntries RPC to {node_url} timed out")
            return None
        except httpx.RequestError as e:
            logger.warning(f"AppendEntries RPC to {node_url} failed: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error in AppendEntries RPC to {node_url}: {e}")
            return None
