"""
Unit tests for text chunker

Tests focus on edge cases that previously caused infinite loops:
- Files ending near a breakpoint
- Files where breakpoint logic could cause backwards progress
- Various file sizes that trigger different chunking paths
"""

from ingestion.services.text_chunker import TextChunker


class TestTextChunker:
    """Test text chunker behavior, especially edge cases"""

    def test_small_file_single_chunk(self):
        """Files smaller than chunk_size should return a single chunk"""
        chunker = TextChunker(chunk_size=512, overlap=50)
        text = "This is a small file."

        chunks = list(chunker.chunk_text(text, "small.txt"))

        assert len(chunks) == 1
        assert chunks[0].content == text
        assert chunks[0].chunk_index == 0

    def test_exact_chunk_size(self):
        """File exactly at chunk_size should return 1 chunk"""
        chunker = TextChunker(chunk_size=512, overlap=50)
        text = "x" * 512

        chunks = list(chunker.chunk_text(text, "exact.txt"))

        assert len(chunks) == 1

    def test_slightly_larger_than_chunk_size(self):
        """File slightly larger than chunk_size should return 2 chunks with overlap"""
        chunker = TextChunker(chunk_size=512, overlap=50)
        text = "x" * 600

        chunks = list(chunker.chunk_text(text, "larger.txt"))

        assert len(chunks) == 2
        # Verify overlap exists
        assert chunks[0].char_end > chunks[1].char_start

    def test_no_infinite_loop_at_file_end(self):
        """
        Regression test: Files with breakpoints near the end should not cause infinite loops.

        This was the bug causing OOM - breakpoints at positions where (position - overlap <= start)
        would cause the chunker to loop infinitely.
        """
        chunker = TextChunker(chunk_size=512, overlap=50)

        # Create a file that ends with a newline at a position that previously caused issues
        # File size: 3538 chars (from actual failing case)
        text = "x" * 3400 + "\n" + "x" * 137

        chunks = list(chunker.chunk_text(text, "edge_case.txt"))

        # Should complete without hanging
        # Expected chunks: ~(3538 / (512-50)) = ~8 chunks
        assert 7 <= len(chunks) <= 10, f"Got {len(chunks)} chunks, expected 7-10"

        # Verify all chunks are properly bounded
        for i, chunk in enumerate(chunks):
            assert chunk.char_start < chunk.char_end, f"Chunk {i} has invalid bounds"
            assert chunk.chunk_index == i

    def test_multiple_edge_case_sizes(self):
        """Test various file sizes that previously caused warnings"""
        chunker = TextChunker(chunk_size=512, overlap=50)

        # Sizes from actual failing cases
        problem_sizes = [
            1032,  # .pre-commit-config.yaml
            1049,  # user_data.sh.tpl
            1179,  # CLAUDE.md
            2457,  # dev.tfvars
            3538,  # .terraform.lock.hcl
            4849,  # VECTORIZATION_RESULTS.md
            131483,  # uv.lock (large file)
        ]

        for size in problem_sizes:
            text = "x" * size
            chunks = list(chunker.chunk_text(text, f"size_{size}.txt"))

            # Expected chunks with safety margin
            expected_min = (size // (512 - 50)) - 2
            expected_max = (size // (512 - 50)) + 15

            assert (
                expected_min <= len(chunks) <= expected_max
            ), f"File size {size}: got {len(chunks)} chunks, expected {expected_min}-{expected_max}"

            # Verify no duplicate chunk indices
            indices = [c.chunk_index for c in chunks]
            assert len(indices) == len(set(indices)), f"Duplicate chunk indices for size {size}"

    def test_breakpoint_at_problematic_position(self):
        """
        Test file with breakpoint at position that would cause backwards progress.

        If a breakpoint is at position P, and P - overlap <= current_start,
        using that breakpoint would cause us to go backwards or stay still.
        """
        chunker = TextChunker(chunk_size=100, overlap=20)

        # Create text where a newline appears at a position that would cause issues
        # Position 85 with overlap 20 means next start would be 65
        # If current start is > 65, this would go backwards
        text = "x" * 85 + "\n" + "y" * 50

        chunks = list(chunker.chunk_text(text, "breakpoint_edge.txt"))

        # Should handle this gracefully without warnings
        assert len(chunks) >= 1

        # Verify forward progress
        for i in range(1, len(chunks)):
            assert (
                chunks[i].char_start >= chunks[i - 1].char_start
            ), f"Chunk {i} went backwards: {chunks[i].char_start} < {chunks[i-1].char_start}"

    def test_no_empty_chunks(self):
        """Chunker should not create empty chunks"""
        chunker = TextChunker(chunk_size=512, overlap=50)
        text = "a" * 1000

        chunks = list(chunker.chunk_text(text, "no_empty.txt"))

        for i, chunk in enumerate(chunks):
            assert len(chunk.content) > 0, f"Chunk {i} is empty"

    def test_breakpoints_respected_when_valid(self):
        """When breakpoints allow forward progress, they should be used"""
        chunker = TextChunker(chunk_size=100, overlap=20)

        # Text with clear sentence boundaries that should be respected
        text = "First sentence here. " * 10 + "Second sentence here. " * 10

        chunks = list(chunker.chunk_text(text, "sentences.txt"))

        # At least some chunks should end with sentence boundaries
        sentence_endings = sum(1 for c in chunks if c.content.rstrip().endswith("."))
        assert sentence_endings > 0, "No chunks respect sentence boundaries"

    def test_overlap_maintained(self):
        """Verify overlap is maintained between consecutive chunks"""
        chunker = TextChunker(chunk_size=100, overlap=20)
        text = "x" * 300

        chunks = list(chunker.chunk_text(text, "overlap.txt"))

        # Check overlap between consecutive chunks
        for i in range(len(chunks) - 1):
            # There should be some overlap (next chunk starts before current ends)
            overlap_size = chunks[i].char_end - chunks[i + 1].char_start
            # Overlap might be less than configured due to stripping, but should exist
            assert overlap_size > 0, f"No overlap between chunks {i} and {i+1}"

    def test_chunk_index_sequential(self):
        """Chunk indices should be sequential starting from 0"""
        chunker = TextChunker(chunk_size=100, overlap=20)
        text = "x" * 500

        chunks = list(chunker.chunk_text(text, "indices.txt"))

        for i, chunk in enumerate(chunks):
            assert chunk.chunk_index == i, f"Chunk at position {i} has index {chunk.chunk_index}"

    def test_empty_text_returns_no_chunks(self):
        """Empty text should return no chunks (not a chunk with 0 length)"""
        chunker = TextChunker(chunk_size=512, overlap=50)

        # Test truly empty
        chunks = list(chunker.chunk_text("", "__init__.py"))
        assert len(chunks) == 0, "Empty text should return 0 chunks"

        # Test whitespace only
        chunks = list(chunker.chunk_text("   \n\t  ", "whitespace.txt"))
        assert len(chunks) == 0, "Whitespace-only text should return 0 chunks"
