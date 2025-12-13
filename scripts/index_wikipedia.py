#!/usr/bin/env python3
"""
Index Wikipedia articles into the Vector Database.

This script:
1. Reads article titles from a file
2. Downloads articles via Wikipedia API
3. Chunks the text content
4. Generates embeddings using Cohere API
5. Indexes chunks into the vector database

Usage:
    python index_wikipedia.py \\
        --articles data/article_lists/wikipedia_100.txt \\
        --library-name "Wikipedia 100" \\
        --cohere-key YOUR_KEY \\
        --api-url http://localhost:8000

The script is designed to be resilient:
- Progress is saved after each article
- Failed articles are tracked and can be retried
- Rate limiting is respected for both Wikipedia and Cohere APIs
- Can resume from last checkpoint
"""

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict

try:
    import requests
except ImportError:
    print("Error: requests library not found. Install with: pip install requests")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("wikipedia_indexing.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# API Configuration
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"
COHERE_API_URL = "https://api.cohere.ai/v1/embed"

# Default chunk settings
DEFAULT_CHUNK_SIZE = 512
DEFAULT_CHUNK_OVERLAP = 50

# Rate limiting
WIKIPEDIA_DELAY = 0.1  # seconds between Wikipedia requests
COHERE_DELAY = 0.1  # seconds between Cohere requests
COHERE_BATCH_SIZE = 96  # Cohere API allows 96 texts per request


@dataclass
class IndexingProgress:
    """Track indexing progress."""
    total_articles: int = 0
    processed_articles: int = 0
    failed_articles: List[str] = None
    successful_articles: List[str] = None
    total_chunks: int = 0
    library_id: Optional[str] = None
    last_processed: Optional[str] = None

    def __post_init__(self):
        if self.failed_articles is None:
            self.failed_articles = []
        if self.successful_articles is None:
            self.successful_articles = []


class WikipediaIndexer:
    """Index Wikipedia articles into the Vector Database."""

    def __init__(
        self,
        api_url: str,
        cohere_key: str,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        progress_file: Optional[Path] = None
    ):
        """
        Initialize the Wikipedia indexer.

        Args:
            api_url: Vector DB API base URL
            cohere_key: Cohere API key
            chunk_size: Size of text chunks in characters
            chunk_overlap: Overlap between chunks in characters
            progress_file: File to save progress (for resuming)
        """
        self.api_url = api_url.rstrip("/")
        self.cohere_key = cohere_key
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.progress_file = progress_file or Path("wikipedia_indexing_progress.json")

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "WikipediaIndexer/1.0 (Educational Project)"
        })

        self.progress = self._load_progress()

    def _load_progress(self) -> IndexingProgress:
        """Load progress from file if it exists."""
        if self.progress_file.exists():
            try:
                with open(self.progress_file, "r") as f:
                    data = json.load(f)
                    return IndexingProgress(**data)
            except Exception as e:
                logger.warning(f"Could not load progress file: {e}")
        return IndexingProgress()

    def _save_progress(self):
        """Save current progress to file."""
        try:
            with open(self.progress_file, "w") as f:
                json.dump(asdict(self.progress), f, indent=2)
        except Exception as e:
            logger.error(f"Could not save progress: {e}")

    def create_library(self, name: str, description: str, vector_dim: int = 1024) -> str:
        """
        Create a library in the vector database.

        Args:
            name: Library name
            description: Library description
            vector_dim: Vector dimension (Cohere embed-english-v3.0 = 1024)

        Returns:
            Library ID
        """
        if self.progress.library_id:
            logger.info(f"Using existing library: {self.progress.library_id}")
            return self.progress.library_id

        url = f"{self.api_url}/api/v1/libraries"
        payload = {
            "name": name,
            "description": description,
            "vector_dimension": vector_dim,
            "index_type": "flat",  # Start with flat, can be changed later
            "metadata": {
                "source": "Wikipedia",
                "chunk_size": self.chunk_size,
                "chunk_overlap": self.chunk_overlap
            }
        }

        try:
            response = self.session.post(url, json=payload)
            response.raise_for_status()
            library_id = response.json()["library_id"]
            logger.info(f"Created library: {library_id}")
            self.progress.library_id = library_id
            self._save_progress()
            return library_id
        except requests.RequestException as e:
            logger.error(f"Failed to create library: {e}")
            raise

    def fetch_article(self, title: str) -> Optional[Dict[str, Any]]:
        """
        Fetch a Wikipedia article.

        Args:
            title: Article title

        Returns:
            Article data or None if failed
        """
        params = {
            "action": "query",
            "format": "json",
            "titles": title,
            "prop": "extracts|categories|info",
            "explaintext": True,
            "exsectionformat": "plain",
            "inprop": "url",
            "cllimit": "max"
        }

        try:
            response = self.session.get(WIKIPEDIA_API_URL, params=params)
            response.raise_for_status()
            data = response.json()

            pages = data.get("query", {}).get("pages", {})
            if not pages:
                return None

            page_id, page_data = next(iter(pages.items()))

            if page_id == "-1":
                logger.warning(f"Article not found: {title}")
                return None

            return {
                "page_id": page_id,
                "title": page_data.get("title", title),
                "content": page_data.get("extract", ""),
                "url": page_data.get("fullurl", ""),
                "categories": [
                    cat["title"].replace("Category:", "")
                    for cat in page_data.get("categories", [])
                ]
            }

        except requests.RequestException as e:
            logger.error(f"Error fetching article '{title}': {e}")
            return None

    def chunk_text(self, text: str) -> List[str]:
        """
        Split text into overlapping chunks.

        Args:
            text: Text to chunk

        Returns:
            List of text chunks
        """
        if len(text) <= self.chunk_size:
            return [text]

        chunks = []
        start = 0

        while start < len(text):
            end = start + self.chunk_size
            chunk = text[start:end]

            # Try to break at sentence boundary
            if end < len(text):
                last_period = chunk.rfind(". ")
                if last_period > self.chunk_size * 0.5:
                    chunk = chunk[:last_period + 1]
                    end = start + last_period + 1

            chunks.append(chunk.strip())
            start = end - self.chunk_overlap

        return [c for c in chunks if c]  # Remove empty chunks

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """
        Generate embeddings using Cohere API.

        Args:
            texts: List of texts to embed

        Returns:
            List of embedding vectors
        """
        url = COHERE_API_URL
        headers = {
            "Authorization": f"Bearer {self.cohere_key}",
            "Content-Type": "application/json"
        }

        # Process in batches
        all_embeddings = []

        for i in range(0, len(texts), COHERE_BATCH_SIZE):
            batch = texts[i:i + COHERE_BATCH_SIZE]

            payload = {
                "texts": batch,
                "model": "embed-english-v3.0",
                "input_type": "search_document",
                "embedding_types": ["float"]
            }

            try:
                response = self.session.post(url, json=payload, headers=headers)
                response.raise_for_status()

                embeddings = response.json()["embeddings"]["float"]
                all_embeddings.extend(embeddings)

                logger.debug(f"Generated {len(embeddings)} embeddings")

                # Rate limiting
                if i + COHERE_BATCH_SIZE < len(texts):
                    time.sleep(COHERE_DELAY)

            except requests.RequestException as e:
                logger.error(f"Error generating embeddings: {e}")
                raise

        return all_embeddings

    def index_article(
        self,
        library_id: str,
        article: Dict[str, Any]
    ) -> Tuple[bool, int]:
        """
        Index a single article into the vector database.

        Args:
            library_id: Library ID
            article: Article data

        Returns:
            (success, num_chunks)
        """
        title = article["title"]
        content = article["content"]

        if not content:
            logger.warning(f"Article '{title}' has no content")
            return False, 0

        # Chunk the text
        chunks = self.chunk_text(content)
        logger.info(f"  Created {len(chunks)} chunks")

        # Generate embeddings
        try:
            embeddings = self.generate_embeddings(chunks)
        except Exception as e:
            logger.error(f"  Failed to generate embeddings: {e}")
            return False, 0

        # Create document
        doc_url = f"{self.api_url}/api/v1/libraries/{library_id}/documents"
        doc_payload = {
            "title": title,
            "content": content,
            "metadata": {
                "url": article["url"],
                "categories": article["categories"],
                "source": "Wikipedia",
                "page_id": article["page_id"]
            }
        }

        try:
            response = self.session.post(doc_url, json=doc_payload)
            response.raise_for_status()
            document_id = response.json()["document_id"]
            logger.info(f"  Created document: {document_id}")
        except requests.RequestException as e:
            logger.error(f"  Failed to create document: {e}")
            return False, 0

        # Create chunks
        chunk_url = f"{self.api_url}/api/v1/libraries/{library_id}/documents/{document_id}/chunks"

        for i, (chunk_text, embedding) in enumerate(zip(chunks, embeddings)):
            chunk_payload = {
                "content": chunk_text,
                "vector": embedding,
                "metadata": {
                    "chunk_index": i,
                    "document_title": title
                }
            }

            try:
                response = self.session.post(chunk_url, json=chunk_payload)
                response.raise_for_status()
            except requests.RequestException as e:
                logger.error(f"  Failed to create chunk {i}: {e}")
                # Continue with other chunks

        logger.info(f"  ✓ Indexed {len(chunks)} chunks")
        return True, len(chunks)

    def index_articles_from_titles(
        self,
        library_id: str,
        titles: List[str],
        resume: bool = True
    ):
        """
        Index multiple articles by fetching them from Wikipedia API.

        Args:
            library_id: Library ID
            titles: List of article titles
            resume: Resume from last checkpoint
        """
        self.progress.total_articles = len(titles)
        self.progress.library_id = library_id

        # Filter out already processed articles if resuming
        if resume and self.progress.successful_articles:
            processed_set = set(self.progress.successful_articles)
            titles = [t for t in titles if t not in processed_set]
            logger.info(f"Resuming: {len(titles)} articles remaining")

        logger.info(f"Indexing {len(titles)} articles into library {library_id}")

        for i, title in enumerate(titles, 1):
            logger.info(f"[{self.progress.processed_articles + 1}/{self.progress.total_articles}] {title}")

            # Fetch article
            article = self.fetch_article(title)
            time.sleep(WIKIPEDIA_DELAY)

            if not article:
                self.progress.failed_articles.append(title)
                self._save_progress()
                continue

            # Index article
            success, num_chunks = self.index_article(library_id, article)

            if success:
                self.progress.successful_articles.append(title)
                self.progress.total_chunks += num_chunks
            else:
                self.progress.failed_articles.append(title)

            self.progress.processed_articles += 1
            self.progress.last_processed = title
            self._save_progress()

            # Progress report
            if self.progress.processed_articles % 10 == 0:
                self._print_status()

        # Final report
        self._print_final_report()

    def index_articles_from_json(
        self,
        library_id: str,
        articles: List[Dict[str, Any]],
        resume: bool = True
    ):
        """
        Index multiple articles from pre-downloaded JSON data.

        Args:
            library_id: Library ID
            articles: List of article dictionaries
            resume: Resume from last checkpoint
        """
        self.progress.total_articles = len(articles)
        self.progress.library_id = library_id

        # Filter out already processed articles if resuming
        if resume and self.progress.successful_articles:
            processed_set = set(self.progress.successful_articles)
            articles = [a for a in articles if a["title"] not in processed_set]
            logger.info(f"Resuming: {len(articles)} articles remaining")

        logger.info(f"Indexing {len(articles)} articles from JSON into library {library_id}")

        for i, article in enumerate(articles, 1):
            title = article["title"]
            logger.info(f"[{self.progress.processed_articles + 1}/{self.progress.total_articles}] {title}")

            # Index article (already downloaded, no fetch needed)
            success, num_chunks = self.index_article(library_id, article)

            if success:
                self.progress.successful_articles.append(title)
                self.progress.total_chunks += num_chunks
            else:
                self.progress.failed_articles.append(title)

            self.progress.processed_articles += 1
            self.progress.last_processed = title
            self._save_progress()

            # Progress report
            if self.progress.processed_articles % 10 == 0:
                self._print_status()

        # Final report
        self._print_final_report()

    def _print_final_report(self):
        """Print final indexing report."""
        logger.info("\n" + "=" * 60)
        logger.info("INDEXING COMPLETE")
        logger.info("=" * 60)
        self._print_status()

        if self.progress.failed_articles:
            logger.warning(f"\nFailed articles ({len(self.progress.failed_articles)}):")
            for title in self.progress.failed_articles:
                logger.warning(f"  - {title}")

    def _print_status(self):
        """Print current indexing status."""
        success_rate = (
            len(self.progress.successful_articles) / self.progress.processed_articles * 100
            if self.progress.processed_articles > 0
            else 0
        )

        logger.info(f"\nStatus:")
        logger.info(f"  Processed: {self.progress.processed_articles}/{self.progress.total_articles}")
        logger.info(f"  Successful: {len(self.progress.successful_articles)} ({success_rate:.1f}%)")
        logger.info(f"  Failed: {len(self.progress.failed_articles)}")
        logger.info(f"  Total chunks: {self.progress.total_chunks}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Index Wikipedia articles into Vector Database"
    )
    parser.add_argument(
        "-a", "--articles",
        type=Path,
        help="File with article titles (one per line)"
    )
    parser.add_argument(
        "--articles-json",
        type=Path,
        help="JSON file with pre-downloaded articles"
    )
    parser.add_argument(
        "-l", "--library-name",
        default="Wikipedia",
        help="Library name (default: Wikipedia)"
    )
    parser.add_argument(
        "-d", "--library-description",
        default="Wikipedia articles indexed for semantic search",
        help="Library description"
    )
    parser.add_argument(
        "--api-url",
        default="http://localhost:8000",
        help="Vector DB API URL (default: http://localhost:8000)"
    )
    parser.add_argument(
        "--cohere-key",
        help="Cohere API key (or set COHERE_API_KEY env var)"
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help=f"Chunk size in characters (default: {DEFAULT_CHUNK_SIZE})"
    )
    parser.add_argument(
        "--chunk-overlap",
        type=int,
        default=DEFAULT_CHUNK_OVERLAP,
        help=f"Chunk overlap in characters (default: {DEFAULT_CHUNK_OVERLAP})"
    )
    parser.add_argument(
        "--progress-file",
        type=Path,
        help="Progress file for resuming (default: wikipedia_indexing_progress.json)"
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Don't resume from last checkpoint"
    )

    args = parser.parse_args()

    # Get Cohere API key
    cohere_key = args.cohere_key or os.environ.get("COHERE_API_KEY")
    if not cohere_key:
        parser.error("Cohere API key required (--cohere-key or COHERE_API_KEY env var)")

    # Validate input
    if not args.articles and not args.articles_json:
        parser.error("Either --articles or --articles-json must be specified")

    # Create indexer
    indexer = WikipediaIndexer(
        api_url=args.api_url,
        cohere_key=cohere_key,
        chunk_size=args.chunk_size,
        chunk_overlap=args.chunk_overlap,
        progress_file=args.progress_file
    )

    # Create library
    library_id = indexer.create_library(
        name=args.library_name,
        description=args.library_description
    )

    # Index articles
    if args.articles_json:
        # Load from JSON file (pre-downloaded)
        if not args.articles_json.exists():
            parser.error(f"Articles JSON file not found: {args.articles_json}")

        logger.info(f"Loading articles from {args.articles_json}")

        with open(args.articles_json, "r", encoding="utf-8") as f:
            articles = json.load(f)

        if not articles:
            parser.error(f"No articles found in {args.articles_json}")

        logger.info(f"Loaded {len(articles)} articles from JSON")

        # Index from JSON
        indexer.index_articles_from_json(
            library_id=library_id,
            articles=articles,
            resume=not args.no_resume
        )

    else:
        # Load from title list (will fetch from Wikipedia)
        if not args.articles.exists():
            parser.error(f"Article list file not found: {args.articles}")

        with open(args.articles, "r", encoding="utf-8") as f:
            titles = [
                line.strip()
                for line in f
                if line.strip() and not line.strip().startswith("#")
            ]

        if not titles:
            parser.error(f"No articles found in {args.articles}")

        logger.info(f"Loaded {len(titles)} article titles from {args.articles}")

        # Index from titles (will fetch)
        indexer.index_articles_from_titles(
            library_id=library_id,
            titles=titles,
            resume=not args.no_resume
        )


if __name__ == "__main__":
    import os
    main()
