"""LLM service for answer generation using configurable API endpoint.

This service is designed to be isolated and extractable to a separate microservice.
It works with any LLM API endpoint (Anthropic, OpenAI, local models, AWS Bedrock via proxy).

Design considerations for future extraction:
- No dependencies on other vectordb services (only config)
- Async interface for scalability
- Clear error handling and retry logic
- Can be deployed as a separate service with minimal changes
- Circuit breaker protection against LLM API failures
"""

import logging
from typing import List

import httpx

from ..config import settings
from ..resilience.circuit_breaker_custom import CircuitBreaker

logger = logging.getLogger(__name__)


class LLMService:
    """Service for generating answers using a configurable LLM API endpoint.

    This service is intentionally isolated and provider-agnostic. It can work with:
    - Anthropic API (https://api.anthropic.com/v1/messages)
    - OpenAI API (https://api.openai.com/v1/chat/completions)
    - AWS Bedrock (via proxy or direct)
    - Local models (Ollama, vLLM, etc.)
    - Any custom LLM endpoint

    Configuration via environment variables:
    - LLM_API_URL: API endpoint URL
    - LLM_API_KEY: API key for authentication
    - LLM_MODEL: Model name/ID

    Future extraction path:
    1. Deploy this service independently
    2. Add REST API wrapper around generate_answer()
    3. Update vectordb to call HTTP endpoint instead of direct method call
    4. Scale LLM service independently from vector search
    """

    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ):
        """Initialize the LLM service with API configuration.

        Args:
            api_url: LLM API endpoint URL. If None, uses settings.llm_api_url
            api_key: API key for authentication. If None, uses settings.llm_api_key
            model: Model name/ID. If None, uses settings.llm_model

        Note:
            Configuration priority: constructor args > environment variables
        """
        self._api_url = api_url or settings.llm_api_url
        self._api_key = api_key or settings.llm_api_key
        self._model = model or settings.llm_model
        self._client = httpx.AsyncClient(timeout=60.0)

        # Initialize circuit breaker for LLM API protection
        self._circuit_breaker = CircuitBreaker(
            name="llm_api",
            failure_threshold=5,  # Open circuit after 5 consecutive failures
            reset_timeout=30,  # Wait 30s before trying half_open
            success_threshold=2,  # Need 2 successes in half_open to close
        )

        logger.info(
            f"LLMService initialized with circuit breaker: url={self._api_url}, model={self._model}"
        )

    async def generate_answer(
        self,
        query: str,
        chunks: List[str],
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> str:
        """Generate an answer based on query and retrieved chunks.

        This method formats a RAG prompt with the retrieved chunks and sends it
        to the configured LLM API to generate a natural language answer.

        Protected by circuit breaker to prevent cascading failures when LLM API is down.

        Supports Anthropic API format (Claude models).

        Args:
            query: The user's question
            chunks: List of relevant text chunks retrieved from vector search
            max_tokens: Maximum tokens in the generated response (default: 1024)
            temperature: Sampling temperature for generation (default: 0.7)

        Returns:
            Generated answer as a string

        Raises:
            ValueError: If query or chunks are empty
            Exception: If LLM API call fails
            CircuitBreakerError: If circuit breaker is open

        Example:
            >>> service = LLMService()
            >>> chunks = ["Quantum mechanics is...", "Wave functions describe..."]
            >>> answer = await service.generate_answer("What is quantum mechanics?", chunks)
            >>> print(answer)
            "Quantum mechanics is a fundamental theory in physics..."
        """
        if not query or not query.strip():
            raise ValueError("Query cannot be empty")

        if not chunks:
            raise ValueError("Chunks list cannot be empty")

        @self._circuit_breaker.protect
        async def _call_llm_api() -> str:
            # Format the RAG prompt with retrieved chunks
            prompt = self._format_rag_prompt(query, chunks)

            logger.debug(
                f"Generating answer for query (length: {len(query)} chars) "
                f"with {len(chunks)} chunks"
            )

            # Prepare request for Anthropic API format
            # This format is used by Anthropic's Claude API
            request_body = {
                "model": self._model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
            }

            headers = {
                "Content-Type": "application/json",
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
            }

            # Call LLM API
            response = await self._client.post(
                self._api_url,
                json=request_body,
                headers=headers,
            )

            response.raise_for_status()

            # Parse response
            response_data = response.json()

            # Extract the generated text from Anthropic API response format
            answer: str = response_data["content"][0]["text"]

            logger.info(
                f"Generated answer successfully: "
                f"input_tokens={response_data.get('usage', {}).get('input_tokens', 0)}, "
                f"output_tokens={response_data.get('usage', {}).get('output_tokens', 0)}"
            )

            return answer

        try:
            return await _call_llm_api()
        except httpx.HTTPStatusError as e:
            logger.error(f"LLM API error (HTTP {e.response.status_code}): {e}")
            raise Exception(
                f"Failed to generate answer via LLM API: HTTP {e.response.status_code}"
            ) from e
        except Exception as e:
            logger.error(f"Unexpected error during answer generation: {e}")
            raise Exception(f"Failed to generate answer: {e}") from e

    def _format_rag_prompt(self, query: str, chunks: List[str]) -> str:
        """Format a RAG prompt with query and retrieved chunks.

        Creates a structured prompt that provides context from retrieved chunks
        and asks the LLM to answer based on that context.

        Args:
            query: The user's question
            chunks: List of relevant text chunks

        Returns:
            Formatted prompt string

        Example:
            >>> prompt = service._format_rag_prompt(
            ...     "What is quantum mechanics?",
            ...     ["Quantum mechanics is...", "Wave functions..."]
            ... )
        """
        # Format chunks with document numbers for clarity
        context = "\n\n".join([f"[Document {i+1}]\n{chunk}" for i, chunk in enumerate(chunks)])

        prompt = f"""Based on the following documents, answer the question. Be concise and accurate.

Documents:
{context}

Question: {query}

Answer (2-3 sentences):"""

        return prompt

    async def close(self) -> None:
        """Close the HTTP client connection."""
        await self._client.aclose()


__all__ = ["LLMService"]
