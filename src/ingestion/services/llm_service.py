"""
LLM Service for content detection

Uses Claude API to detect content type (code, text, markdown, etc.)
"""

import logging
import os
from typing import Literal

import httpx

logger = logging.getLogger(__name__)

ContentType = Literal["code-python", "code-javascript", "code-other", "text", "markdown"]


class LLMService:
    """Service for LLM-based content detection"""

    def __init__(self):
        self.api_url = os.getenv("LLM_API_URL", "https://api.anthropic.com/v1/messages")
        self.api_key = os.getenv("LLM_API_KEY", "")
        self.model = os.getenv("LLM_MODEL", "claude-3-haiku-20240307")

        if not self.api_key:
            logger.warning("LLM_API_KEY not set, content detection will fail")

    async def detect_content_type(self, content: str, filename: str) -> tuple[ContentType, float]:
        """
        Detect the type of content using LLM.

        Args:
            content: The content to analyze (first 2000 chars)
            filename: The filename (for context)

        Returns:
            Tuple of (content_type, confidence)
        """
        # Truncate content for analysis (save API costs)
        sample = content[:2000]

        prompt = f"""Analyze this file and determine its type.

Filename: {filename}

Content sample:
```
{sample}
```

Respond with ONLY one of these content types:
- code-python (if Python code)
- code-javascript (if JavaScript/TypeScript code)
- code-other (if other programming language)
- text (if plain text, articles, documentation)
- markdown (if Markdown formatted text)

Your response must be ONLY the content type, nothing else."""

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.api_url,
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "max_tokens": 50,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=30.0,
                )
                response.raise_for_status()

                result = response.json()
                content_type_str = result["content"][0]["text"].strip().lower()

                # Validate and map to ContentType
                valid_types: list[ContentType] = [
                    "code-python",
                    "code-javascript",
                    "code-other",
                    "text",
                    "markdown",
                ]

                if content_type_str in valid_types:
                    return content_type_str, 0.9  # High confidence
                else:
                    # Fallback to heuristics
                    logger.warning(
                        f"LLM returned invalid type '{content_type_str}', using heuristics"
                    )
                    return self._detect_by_extension(filename), 0.5

        except Exception as e:
            logger.error(f"LLM content detection failed: {e}, falling back to heuristics")
            return self._detect_by_extension(filename), 0.3

    def _detect_by_extension(self, filename: str) -> ContentType:
        """Fallback: Detect content type by file extension"""
        ext = filename.lower().split(".")[-1] if "." in filename else ""

        if ext in ["py", "pyw"]:
            return "code-python"
        elif ext in ["js", "ts", "jsx", "tsx", "mjs"]:
            return "code-javascript"
        elif ext in [
            "java",
            "c",
            "cpp",
            "h",
            "hpp",
            "go",
            "rs",
            "rb",
            "php",
            "cs",
            "swift",
        ]:
            return "code-other"
        elif ext in ["md", "markdown"]:
            return "markdown"
        else:
            return "text"
