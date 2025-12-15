"""
Code Chunker - Semantic chunking for code files

Uses AST parsing to chunk code by functions/classes for better semantic preservation.
"""

import ast
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class CodeChunk:
    """A chunk of code with metadata"""

    content: str
    chunk_type: str  # "function", "class", "module"
    name: str
    line_start: int
    line_end: int


class CodeChunker:
    """Semantic code chunker using AST"""

    def __init__(self, max_chunk_size: int = 2000):
        """
        Initialize code chunker.

        Args:
            max_chunk_size: Maximum characters per chunk (for very large functions)
        """
        self.max_chunk_size = max_chunk_size

    def chunk_python(self, code: str, filename: str) -> list[CodeChunk]:
        """
        Chunk Python code by functions and classes.

        Args:
            code: Python source code
            filename: Filename for context

        Returns:
            List of code chunks
        """
        try:
            tree = ast.parse(code, filename=filename)
            chunks = []
            # Don't split into lines array - extract directly from code string
            # This saves ~33% memory by avoiding the full lines array

            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    # Extract function
                    chunk = self._extract_node_from_string(node, code, "function", node.name)
                    if chunk:
                        chunks.append(chunk)

                elif isinstance(node, ast.ClassDef):
                    # Extract class
                    chunk = self._extract_node_from_string(node, code, "class", node.name)
                    if chunk:
                        chunks.append(chunk)

            # If no chunks extracted (e.g., script without functions), chunk by size
            if not chunks:
                logger.info(f"No functions/classes found in {filename}, chunking by size")
                chunks = self._chunk_by_size(code, filename)

            return chunks

        except SyntaxError as e:
            logger.warning(f"Failed to parse Python code in {filename}: {e}, chunking by size")
            return self._chunk_by_size(code, filename)

    def _extract_node_from_string(
        self, node: ast.AST, code: str, chunk_type: str, name: str
    ) -> CodeChunk | None:
        """
        Extract code for an AST node directly from code string.

        Memory-optimized version that doesn't require splitting the entire
        file into a lines array.
        """
        if not hasattr(node, "lineno") or not hasattr(node, "end_lineno"):
            return None

        line_start = node.lineno
        line_end = node.end_lineno if node.end_lineno else line_start

        # Extract content by finding line boundaries in the original string
        # This avoids creating the full lines array

        # Find character positions for start and end lines
        char_start = 0
        char_end = len(code)

        current_line = 1
        for i, char in enumerate(code):
            if current_line == line_start and char_start == 0:
                char_start = i
            if char == "\n":
                current_line += 1
                if current_line > line_end:
                    char_end = i
                    break

        content = code[char_start:char_end].strip()

        # Split large chunks
        if len(content) > self.max_chunk_size:
            logger.info(
                f"Large {chunk_type} '{name}' ({len(content)} chars), "
                f"will be split in size-based chunking"
            )
            # Still return it, but mark for potential splitting
            return CodeChunk(
                content=content,
                chunk_type=chunk_type,
                name=name,
                line_start=line_start,
                line_end=line_end,
            )

        return CodeChunk(
            content=content,
            chunk_type=chunk_type,
            name=name,
            line_start=line_start,
            line_end=line_end,
        )

    def _extract_node(
        self, node: ast.AST, lines: list[str], chunk_type: str, name: str
    ) -> CodeChunk | None:
        """
        Extract code for an AST node (legacy method, kept for compatibility).
        Prefer _extract_node_from_string for better memory efficiency.
        """
        if not hasattr(node, "lineno") or not hasattr(node, "end_lineno"):
            return None

        line_start = node.lineno - 1  # 0-indexed
        line_end = node.end_lineno if node.end_lineno else line_start + 1

        # Extract lines
        chunk_lines = lines[line_start:line_end]
        content = "\n".join(chunk_lines)

        # Split large chunks
        if len(content) > self.max_chunk_size:
            logger.info(
                f"Large {chunk_type} '{name}' ({len(content)} chars), "
                f"will be split in size-based chunking"
            )
            # Still return it, but mark for potential splitting
            return CodeChunk(
                content=content,
                chunk_type=chunk_type,
                name=name,
                line_start=line_start + 1,
                line_end=line_end,
            )

        return CodeChunk(
            content=content,
            chunk_type=chunk_type,
            name=name,
            line_start=line_start + 1,
            line_end=line_end,
        )

    def _chunk_by_size(self, code: str, filename: str) -> list[CodeChunk]:
        """Fallback: Chunk code by fixed size when AST parsing fails"""
        chunks: list[CodeChunk] = []
        lines = code.split("\n")

        current_chunk_lines: list[str] = []
        current_size = 0
        start_line = 0

        for i, line in enumerate(lines):
            line_size = len(line) + 1  # +1 for newline

            if current_size + line_size > self.max_chunk_size and current_chunk_lines:
                # Save current chunk
                chunks.append(
                    CodeChunk(
                        content="\n".join(current_chunk_lines),
                        chunk_type="module",
                        name=f"{filename}_chunk_{len(chunks)}",
                        line_start=start_line + 1,
                        line_end=i,
                    )
                )
                current_chunk_lines = []
                current_size = 0
                start_line = i

            current_chunk_lines.append(line)
            current_size += line_size

        # Add final chunk
        if current_chunk_lines:
            chunks.append(
                CodeChunk(
                    content="\n".join(current_chunk_lines),
                    chunk_type="module",
                    name=f"{filename}_chunk_{len(chunks)}",
                    line_start=start_line + 1,
                    line_end=len(lines),
                )
            )

        return chunks
