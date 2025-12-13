#!/usr/bin/env python3
"""
Download Wikipedia articles via the Wikipedia API.

This script downloads Wikipedia articles using the MediaWiki API,
which is suitable for downloading a small to medium number of articles
(up to ~1000).

For larger datasets, use download_cirrussearch_dump.py instead.
"""

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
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

# Wikipedia API endpoint
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"

# Rate limiting: be respectful to Wikipedia's servers
RATE_LIMIT_DELAY = 0.1  # seconds between requests


class WikipediaDownloader:
    """Download Wikipedia articles via the MediaWiki API."""

    def __init__(
        self,
        output_dir: Path,
        rate_limit_delay: float = RATE_LIMIT_DELAY
    ):
        """
        Initialize the Wikipedia downloader.

        Args:
            output_dir: Directory to save downloaded articles
            rate_limit_delay: Seconds to wait between API requests
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.rate_limit_delay = rate_limit_delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "WikipediaDownloader/1.0 (Educational Project)"
        })

    def get_article(self, title: str) -> Optional[Dict[str, Any]]:
        """
        Fetch a single Wikipedia article.

        Args:
            title: Article title

        Returns:
            Dictionary with article data or None if not found
        """
        params = {
            "action": "query",
            "format": "json",
            "titles": title,
            "prop": "extracts|categories|info|pageprops",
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
                logger.warning(f"Article not found: {title}")
                return None

            # Get the first (and only) page
            page_id, page_data = next(iter(pages.items()))

            if page_id == "-1":
                logger.warning(f"Article not found: {title}")
                return None

            # Extract article information
            article = {
                "page_id": page_id,
                "title": page_data.get("title", title),
                "content": page_data.get("extract", ""),
                "url": page_data.get("fullurl", ""),
                "categories": [
                    cat["title"].replace("Category:", "")
                    for cat in page_data.get("categories", [])
                ],
                "page_props": page_data.get("pageprops", {})
            }

            return article

        except requests.RequestException as e:
            logger.error(f"Error fetching article '{title}': {e}")
            return None

    def download_articles(
        self,
        titles: List[str],
        output_file: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """
        Download multiple Wikipedia articles.

        Args:
            titles: List of article titles
            output_file: Optional path to save articles as JSON

        Returns:
            List of article dictionaries
        """
        articles = []
        failed = []

        logger.info(f"Downloading {len(titles)} articles...")

        for i, title in enumerate(titles, 1):
            logger.info(f"[{i}/{len(titles)}] Downloading: {title}")

            article = self.get_article(title)

            if article:
                articles.append(article)
                logger.info(f"  ✓ Downloaded ({len(article['content'])} chars)")
            else:
                failed.append(title)
                logger.warning(f"  ✗ Failed")

            # Rate limiting
            if i < len(titles):
                time.sleep(self.rate_limit_delay)

        logger.info(f"\nCompleted: {len(articles)}/{len(titles)} articles downloaded")

        if failed:
            logger.warning(f"Failed articles ({len(failed)}): {', '.join(failed)}")

        # Save to file if specified
        if output_file:
            self._save_articles(articles, output_file)

        return articles

    def _save_articles(self, articles: List[Dict[str, Any]], output_file: Path):
        """Save articles to a JSON file."""
        output_path = self.output_dir / output_file

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(articles, f, indent=2, ensure_ascii=False)

        logger.info(f"Saved {len(articles)} articles to {output_path}")

    def download_from_list_file(self, list_file: Path) -> List[Dict[str, Any]]:
        """
        Download articles from a text file containing titles (one per line).

        Args:
            list_file: Path to file with article titles

        Returns:
            List of article dictionaries
        """
        with open(list_file, "r", encoding="utf-8") as f:
            titles = [
                line.strip()
                for line in f
                if line.strip() and not line.strip().startswith("#")
            ]

        output_file = list_file.stem + "_articles.json"
        return self.download_articles(titles, output_file=Path(output_file))


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Download Wikipedia articles via the MediaWiki API"
    )
    parser.add_argument(
        "-t", "--titles",
        nargs="+",
        help="Article titles to download"
    )
    parser.add_argument(
        "-f", "--file",
        type=Path,
        help="File containing article titles (one per line)"
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=Path("wikipedia_articles.json"),
        help="Output JSON file (default: wikipedia_articles.json)"
    )
    parser.add_argument(
        "-d", "--output-dir",
        type=Path,
        default=Path("data"),
        help="Output directory (default: data)"
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=RATE_LIMIT_DELAY,
        help=f"Delay between requests in seconds (default: {RATE_LIMIT_DELAY})"
    )

    args = parser.parse_args()

    if not args.titles and not args.file:
        parser.error("Either --titles or --file must be specified")

    # Create downloader
    downloader = WikipediaDownloader(
        output_dir=args.output_dir,
        rate_limit_delay=args.delay
    )

    # Download articles
    if args.file:
        articles = downloader.download_from_list_file(args.file)
    else:
        articles = downloader.download_articles(args.titles, output_file=args.output)

    # Print summary
    if articles:
        total_chars = sum(len(a["content"]) for a in articles)
        logger.info(f"\n=== Summary ===")
        logger.info(f"Articles downloaded: {len(articles)}")
        logger.info(f"Total content: {total_chars:,} characters")
        logger.info(f"Average length: {total_chars // len(articles):,} chars/article")


if __name__ == "__main__":
    main()
