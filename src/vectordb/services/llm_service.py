"""LLM service using AWS Bedrock for answer generation.

This service is designed to be isolated and extractable to a separate microservice.
It encapsulates all LLM generation logic and can be easily replaced with
different providers or deployed independently.

Design considerations for future extraction:
- No dependencies on other vectordb services (only config)
- Async interface for scalability
- Clear error handling and retry logic
- Can be deployed as a separate service with minimal changes
"""

import json
import logging
from typing import List

import boto3
from botocore.exceptions import ClientError


logger = logging.getLogger(__name__)


class BedrockLLMService:
    """Service for generating answers using AWS Bedrock (Claude 3 Haiku).

    This service is intentionally isolated to facilitate future extraction
    to a separate microservice. It has no dependencies on other vectordb
    components beyond configuration.

    Uses Claude 3 Haiku for cost-effective answer generation:
    - Model ID: anthropic.claude-3-haiku-20240307-v1:0
    - Cost: $0.25 per 1M input tokens, $1.25 per 1M output tokens
    - Speed: 1-3 seconds typical response time

    Future extraction path:
    1. Deploy this service independently
    2. Add REST API wrapper around generate_answer()
    3. Update vectordb to call HTTP endpoint instead of direct method call
    4. Scale LLM service independently from vector search
    """

    def __init__(self, region_name: str = "us-east-1"):
        """Initialize the LLM service with AWS Bedrock client.

        Args:
            region_name: AWS region for Bedrock service (default: us-east-1)

        Note:
            AWS credentials are obtained from:
            1. Environment variables (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY)
            2. IAM role (when running on EKS)
            3. AWS credentials file (~/.aws/credentials)
        """
        self._region_name = region_name
        self._client = boto3.client(
            service_name="bedrock-runtime",
            region_name=region_name,
        )
        self._model_id = "anthropic.claude-3-haiku-20240307-v1:0"

        logger.info(f"BedrockLLMService initialized: region={region_name}, model={self._model_id}")

    async def generate_answer(
        self,
        query: str,
        chunks: List[str],
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> str:
        """Generate an answer based on query and retrieved chunks.

        This method formats a RAG prompt with the retrieved chunks and sends it
        to Claude 3 Haiku via AWS Bedrock to generate a natural language answer.

        Args:
            query: The user's question
            chunks: List of relevant text chunks retrieved from vector search
            max_tokens: Maximum tokens in the generated response (default: 1024)
            temperature: Sampling temperature for generation (default: 0.7)

        Returns:
            Generated answer as a string

        Raises:
            ValueError: If query or chunks are empty
            Exception: If AWS Bedrock API call fails

        Example:
            >>> service = BedrockLLMService()
            >>> chunks = ["Quantum mechanics is...", "Wave functions describe..."]
            >>> answer = await service.generate_answer("What is quantum mechanics?", chunks)
            >>> print(answer)
            "Quantum mechanics is a fundamental theory in physics..."
        """
        if not query or not query.strip():
            raise ValueError("Query cannot be empty")

        if not chunks:
            raise ValueError("Chunks list cannot be empty")

        try:
            # Format the RAG prompt with retrieved chunks
            prompt = self._format_rag_prompt(query, chunks)

            logger.debug(
                f"Generating answer for query (length: {len(query)} chars) "
                f"with {len(chunks)} chunks"
            )

            # Prepare the request body for Claude 3 Haiku
            request_body = {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
            }

            # Call AWS Bedrock
            response = self._client.invoke_model(
                modelId=self._model_id,
                body=json.dumps(request_body),
            )

            # Parse response
            response_body = json.loads(response["body"].read())

            # Extract the generated text from Claude's response
            answer = response_body["content"][0]["text"]

            logger.info(
                f"Generated answer successfully: "
                f"input_tokens={response_body.get('usage', {}).get('input_tokens', 0)}, "
                f"output_tokens={response_body.get('usage', {}).get('output_tokens', 0)}"
            )

            return answer

        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "Unknown")
            error_message = e.response.get("Error", {}).get("Message", str(e))
            logger.error(f"AWS Bedrock error ({error_code}): {error_message}")
            raise Exception(
                f"Failed to generate answer via AWS Bedrock: {error_code} - {error_message}"
            ) from e
        except Exception as e:
            logger.error(f"Unexpected error during answer generation: {e}")
            raise Exception(f"Failed to generate answer: {e}") from e

    def _format_rag_prompt(self, query: str, chunks: List[str]) -> str:
        """Format a RAG prompt with query and retrieved chunks.

        Creates a structured prompt that provides context from retrieved chunks
        and asks Claude to answer based on that context.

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


__all__ = ["BedrockLLMService"]
