"""
Text Chunker - Sliding window chunking for text documents

Uses a simple sliding window with overlap to preserve context.
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class TextChunk:
    """A chunk of text with metadata"""

    content: str
    char_start: int
    char_end: int
    chunk_index: int


class TextChunker:
    """Sliding window text chunker"""

    def __init__(self, chunk_size: int = 512, overlap: int = 50):
        """
        Initialize text chunker.

        Args:
            chunk_size: Target chunk size in characters
            overlap: Overlap between chunks in characters
        """
        self.chunk_size = chunk_size
        self.overlap = overlap

    def chunk_text(self, text: str, filename: str) -> Iterator[TextChunk]:
        """
        Chunk text using sliding window.

        Args:
            text: Text content to chunk
            filename: Filename for context

        Yields:
            Text chunks one at a time
        """
        logger.info(f"Starting text chunking for {filename}: {len(text)} chars")

        # Skip empty text - can't create valid chunks with 0 length
        if not text.strip():
            logger.info(f"Skipping empty text for {filename}")
            return

        if len(text) <= self.chunk_size:
            # Text is small enough to be a single chunk
            yield TextChunk(
                content=text,
                char_start=0,
                char_end=len(text),
                chunk_index=0,
            )
            logger.info(f"Chunked {filename}: {len(text)} chars → 1 chunk")
            return

        # Use fixed step size for guaranteed progress
        step = self.chunk_size - self.overlap
        start = 0
        chunk_index = 0

        while start < len(text):
            # Calculate end position
            end = min(start + self.chunk_size, len(text))

            # Try to find a good breakpoint for readability (doesn't affect progress)
            if end < len(text):
                # Search for breakpoints in the last portion of the chunk
                search_start = max(start, end - 100)
                for bp in ["\n\n", "\n", ". ", "! ", "? "]:
                    last_bp = text.rfind(bp, search_start, end)
                    if last_bp != -1:
                        end = last_bp + len(bp)
                        break

            # Extract and yield chunk
            chunk_content = text[start:end].strip()
            if chunk_content:
                yield TextChunk(
                    content=chunk_content,
                    char_start=start,
                    char_end=end,
                    chunk_index=chunk_index,
                )
                chunk_index += 1

            # Early return if we've reached the end of the file
            if end >= len(text):
                return

            # Always advance by fixed step (guarantees termination)
            start += step

        logger.info(
            f"Chunked {filename}: {len(text)} chars → {chunk_index} chunks "
            f"(size={self.chunk_size}, overlap={self.overlap})"
        )
