"""
Text Chunker - Sliding window chunking for text documents

Uses a simple sliding window with overlap to preserve context.
"""

import logging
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

    def chunk_text(self, text: str, filename: str) -> list[TextChunk]:
        """
        Chunk text using sliding window.

        Args:
            text: Text content to chunk
            filename: Filename for context

        Returns:
            List of text chunks
        """
        if len(text) <= self.chunk_size:
            # Text is small enough to be a single chunk
            return [
                TextChunk(
                    content=text,
                    char_start=0,
                    char_end=len(text),
                    chunk_index=0,
                )
            ]

        chunks = []
        start = 0
        chunk_index = 0

        while start < len(text):
            # Calculate end position
            end = min(start + self.chunk_size, len(text))

            # Try to find a good breakpoint (sentence or paragraph boundary)
            if end < len(text):
                # Look for sentence endings
                breakpoints = ["\n\n", "\n", ". ", "! ", "? "]
                best_break = end

                for bp in breakpoints:
                    # Search backwards from end for breakpoint
                    last_bp = text.rfind(bp, start, end)
                    if last_bp != -1 and last_bp > start + (self.chunk_size // 2):
                        best_break = last_bp + len(bp)
                        break

                end = best_break

            # Extract chunk
            chunk_content = text[start:end].strip()

            if chunk_content:  # Skip empty chunks
                chunks.append(
                    TextChunk(
                        content=chunk_content,
                        char_start=start,
                        char_end=end,
                        chunk_index=chunk_index,
                    )
                )
                chunk_index += 1

            # Move to next chunk with overlap
            start = end - self.overlap

            # Prevent infinite loop
            if start >= len(text):
                break

        logger.info(
            f"Chunked {filename}: {len(text)} chars → {len(chunks)} chunks "
            f"(size={self.chunk_size}, overlap={self.overlap})"
        )

        return chunks
