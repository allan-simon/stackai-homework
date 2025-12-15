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
        # Log for debugging OOM issues
        logger.info(f"Starting text chunking for {filename}: {len(text)} chars")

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
        max_chunks = (len(text) // (self.chunk_size - self.overlap)) + 10  # Safety margin

        # Log expected chunks for debugging
        logger.info(f"Expected ~{max_chunks} chunks for {len(text)} char file")

        while start < len(text):
            # Safety check: prevent infinite loop causing OOM
            if chunk_index >= max_chunks:
                logger.error(
                    f"Chunking exceeded max expected chunks ({max_chunks}) - potential infinite loop! "
                    f"File: {filename}, current start: {start}, text length: {len(text)}"
                )
                break

            # Calculate end position
            end = min(start + self.chunk_size, len(text))

            # Try to find a good breakpoint (sentence or paragraph boundary)
            if end < len(text):
                # Look for sentence endings
                breakpoints = ["\n\n", "\n", ". ", "! ", "? "]
                best_break = None

                for bp in breakpoints:
                    # Search backwards from end for breakpoint
                    last_bp = text.rfind(bp, start, end)
                    if last_bp != -1:
                        candidate_end = last_bp + len(bp)
                        # Ensure this breakpoint allows forward progress after applying overlap
                        # After this chunk, next start will be: candidate_end - overlap
                        # This must be > start to make progress
                        if candidate_end - self.overlap > start:
                            best_break = candidate_end
                            break

                # Use the breakpoint if we found a valid one
                if best_break is not None:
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
            next_start = end - self.overlap

            # Prevent infinite loop: ensure we always make progress
            if next_start <= start:
                logger.warning(
                    f"No progress made in chunking (start={start}, next_start={next_start}). "
                    f"Forcing progress to avoid infinite loop."
                )
                next_start = start + 1

            start = next_start

            # Prevent infinite loop
            if start >= len(text):
                break

        logger.info(
            f"Chunked {filename}: {len(text)} chars → {len(chunks)} chunks "
            f"(size={self.chunk_size}, overlap={self.overlap})"
        )

        return chunks
