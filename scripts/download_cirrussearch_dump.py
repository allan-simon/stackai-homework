#!/usr/bin/env python3
"""
Download and process Wikipedia CirrusSearch dumps.

CirrusSearch dumps contain Wikipedia articles in JSON format optimized for
Elasticsearch. They are updated weekly and contain expanded templates.

This is suitable for bulk downloads of large datasets (millions of articles).

For smaller datasets (<1000 articles), use download_wikipedia_articles.py instead.
"""

import argparse
import gzip
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional
from urllib.parse import urljoin

try:
    import requests
except ImportError:
    print("Error: requests library not found. Install with: pip install requests")
    sys.exit(1)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# CirrusSearch dump base URL
CIRRUSSEARCH_BASE_URL = "https://dumps.wikimedia.org/other/cirrussearch/current/"

# Common dump files
DUMP_FILES = {
    "content": "enwiki-{date}-cirrussearch-content.json.gz",
    "general": "enwiki-{date}-cirrussearch-general.json.gz"
}


class CirrusSearchDownloader:
    """Download and process Wikipedia CirrusSearch dumps."""

    def __init__(self, output_dir: Path):
        """
        Initialize the CirrusSearch downloader.

        Args:
            output_dir: Directory to save downloaded dumps
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()

    def get_latest_dump_date(self) -> Optional[str]:
        """
        Get the date of the latest CirrusSearch dump.

        Returns:
            Date string in YYYYMMDD format or None if not found
        """
        try:
            response = self.session.get(CIRRUSSEARCH_BASE_URL)
            response.raise_for_status()

            # Parse HTML to find latest dump date
            # Look for lines like: enwiki-20250610-cirrussearch-content.json.gz
            import re
            pattern = r'enwiki-(\d{8})-cirrussearch-content\.json\.gz'
            matches = re.findall(pattern, response.text)

            if matches:
                latest_date = max(matches)  # Get most recent date
                logger.info(f"Latest dump date: {latest_date}")
                return latest_date

            logger.error("Could not find dump date in listing")
            return None

        except requests.RequestException as e:
            logger.error(f"Error fetching dump listing: {e}")
            return None

    def download_dump(
        self,
        dump_type: str = "content",
        date: Optional[str] = None,
        max_size_gb: Optional[float] = None
    ) -> Optional[Path]:
        """
        Download a CirrusSearch dump file.

        Args:
            dump_type: Type of dump ('content' or 'general')
            date: Dump date (YYYYMMDD) or None for latest
            max_size_gb: Maximum file size to download in GB

        Returns:
            Path to downloaded file or None if failed
        """
        if date is None:
            date = self.get_latest_dump_date()
            if date is None:
                return None

        if dump_type not in DUMP_FILES:
            logger.error(f"Invalid dump type: {dump_type}")
            return None

        filename = DUMP_FILES[dump_type].format(date=date)
        url = urljoin(CIRRUSSEARCH_BASE_URL, filename)
        output_path = self.output_dir / filename

        logger.info(f"Downloading: {filename}")
        logger.info(f"URL: {url}")

        try:
            # Check file size first
            head_response = self.session.head(url)
            head_response.raise_for_status()

            file_size = int(head_response.headers.get("Content-Length", 0))
            file_size_gb = file_size / (1024 ** 3)

            logger.info(f"File size: {file_size_gb:.2f} GB")

            if max_size_gb and file_size_gb > max_size_gb:
                logger.error(
                    f"File size ({file_size_gb:.2f} GB) exceeds "
                    f"max size ({max_size_gb} GB)"
                )
                return None

            # Download with progress
            response = self.session.get(url, stream=True)
            response.raise_for_status()

            downloaded = 0
            chunk_size = 8192

            with open(output_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=chunk_size):
                    f.write(chunk)
                    downloaded += len(chunk)

                    # Progress indicator
                    if downloaded % (100 * 1024 * 1024) == 0:  # Every 100 MB
                        progress = (downloaded / file_size) * 100
                        logger.info(f"Progress: {progress:.1f}%")

            logger.info(f"Downloaded to: {output_path}")
            return output_path

        except requests.RequestException as e:
            logger.error(f"Error downloading dump: {e}")
            return None

    def extract_articles(
        self,
        dump_file: Path,
        max_articles: Optional[int] = None,
        title_filter: Optional[List[str]] = None
    ) -> Generator[Dict[str, Any], None, None]:
        """
        Extract articles from a CirrusSearch dump file.

        CirrusSearch dumps are NDJSON (newline-delimited JSON) with two lines
        per article: metadata line and content line.

        Args:
            dump_file: Path to downloaded dump file
            max_articles: Maximum number of articles to extract
            title_filter: List of titles to extract (None = all)

        Yields:
            Article dictionaries
        """
        logger.info(f"Extracting articles from: {dump_file}")

        title_set = set(title_filter) if title_filter else None
        count = 0

        with gzip.open(dump_file, "rt", encoding="utf-8") as f:
            while True:
                # Read two lines: metadata and content
                metadata_line = f.readline()
                if not metadata_line:
                    break

                content_line = f.readline()
                if not content_line:
                    break

                try:
                    # Parse both lines
                    metadata = json.loads(metadata_line)
                    content = json.loads(content_line)

                    # Extract article data
                    title = content.get("title", "")

                    # Apply title filter
                    if title_set and title not in title_set:
                        continue

                    article = {
                        "page_id": content.get("page_id"),
                        "title": title,
                        "content": content.get("text", ""),
                        "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                        "categories": content.get("category", []),
                        "timestamp": content.get("timestamp"),
                        "namespace": content.get("namespace", 0)
                    }

                    yield article

                    count += 1
                    if count % 1000 == 0:
                        logger.info(f"Extracted {count} articles...")

                    if max_articles and count >= max_articles:
                        break

                except json.JSONDecodeError as e:
                    logger.warning(f"Error parsing JSON: {e}")
                    continue

        logger.info(f"Total articles extracted: {count}")

    def extract_and_save(
        self,
        dump_file: Path,
        output_file: Path,
        max_articles: Optional[int] = None,
        title_filter: Optional[List[str]] = None
    ):
        """
        Extract articles and save to a JSON file.

        Args:
            dump_file: Path to downloaded dump file
            output_file: Path to output JSON file
            max_articles: Maximum number of articles to extract
            title_filter: List of titles to extract
        """
        articles = list(self.extract_articles(
            dump_file,
            max_articles=max_articles,
            title_filter=title_filter
        ))

        output_path = self.output_dir / output_file

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(articles, f, indent=2, ensure_ascii=False)

        logger.info(f"Saved {len(articles)} articles to {output_path}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Download and process Wikipedia CirrusSearch dumps"
    )
    parser.add_argument(
        "-t", "--type",
        choices=["content", "general"],
        default="content",
        help="Dump type (default: content)"
    )
    parser.add_argument(
        "-d", "--date",
        help="Dump date (YYYYMMDD) or latest if not specified"
    )
    parser.add_argument(
        "-o", "--output-dir",
        type=Path,
        default=Path("data"),
        help="Output directory (default: data)"
    )
    parser.add_argument(
        "--max-size",
        type=float,
        help="Maximum file size to download in GB"
    )
    parser.add_argument(
        "--extract",
        action="store_true",
        help="Extract articles after download"
    )
    parser.add_argument(
        "--max-articles",
        type=int,
        help="Maximum articles to extract"
    )
    parser.add_argument(
        "--title-file",
        type=Path,
        help="File with article titles to extract (one per line)"
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=Path("wikipedia_articles.json"),
        help="Output JSON file for extracted articles"
    )

    args = parser.parse_args()

    # Create downloader
    downloader = CirrusSearchDownloader(output_dir=args.output_dir)

    # Download dump
    dump_file = downloader.download_dump(
        dump_type=args.type,
        date=args.date,
        max_size_gb=args.max_size
    )

    if not dump_file:
        logger.error("Download failed")
        sys.exit(1)

    # Extract articles if requested
    if args.extract:
        title_filter = None
        if args.title_file:
            with open(args.title_file, "r", encoding="utf-8") as f:
                title_filter = [line.strip() for line in f if line.strip()]

        downloader.extract_and_save(
            dump_file=dump_file,
            output_file=args.output_json,
            max_articles=args.max_articles,
            title_filter=title_filter
        )


if __name__ == "__main__":
    main()
