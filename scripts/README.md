# Wikipedia Data Scripts

This directory contains scripts for downloading and indexing Wikipedia articles into the Vector Database.

## Overview

### Available Scripts

1. **`download_wikipedia_articles.py`** - Download individual articles via Wikipedia API
2. **`download_cirrussearch_dump.py`** - Download and process bulk Wikipedia dumps
3. **`index_wikipedia.py`** - Index Wikipedia articles into the Vector Database
4. **`download_and_index_wikipedia.sh`** - Simple wrapper for common use cases

### Available Data Sources

#### Wikipedia API
- **Best for:** Small to medium datasets (up to ~1,000 articles)
- **Pros:**
  - Simple to use
  - Always up-to-date
  - Fetches exactly what you need
- **Cons:**
  - Rate limited
  - Slower for large datasets
  - One article at a time

#### CirrusSearch Dumps
- **Best for:** Large datasets (millions of articles)
- **Format:** NDJSON (newline-delimited JSON), gzip compressed
- **Updated:** Weekly
- **Size:** ~30-40 GB compressed for full English Wikipedia
- **Pros:**
  - Bulk download
  - Fast for large datasets
  - Contains expanded templates
- **Cons:**
  - Large file size
  - Need to download full dump
  - Updated weekly (not real-time)

**Official Wikimedia Resources:**
- [Wikipedia Database Downloads](https://en.wikipedia.org/wiki/Wikipedia:Database_download)
- [Wikimedia Dumps](https://dumps.wikimedia.org/backup-index.html)
- [CirrusSearch Dumps](https://dumps.wikimedia.org/other/cirrussearch/current/)
- [Data Dumps Format Documentation](https://meta.wikimedia.org/wiki/Data_dumps/Misc_dumps_format)

## Quick Start

### Prerequisites

```bash
# Install Python dependencies
pip install requests

# Set Cohere API key (get free key at https://cohere.com)
export COHERE_API_KEY='your-key-here'

# Make sure Vector DB is running
docker-compose up -d
```

### Index 100 Articles (Quick Demo)

```bash
./download_and_index_wikipedia.sh wikipedia_100
```

This will index 100 curated articles across diverse topics. Takes about 15-20 minutes.

### Index 1000 Articles (Full Demo)

```bash
./download_and_index_wikipedia.sh wikipedia_1000
```

This will index 1000 curated articles. Takes about 3-4 hours.

### Index Custom Articles

Create a text file with article titles (one per line):

```text
# my_articles.txt
Quantum mechanics
Machine learning
Ancient Rome
William Shakespeare
```

Then index:

```bash
./download_and_index_wikipedia.sh custom my_articles.txt
```

## Detailed Usage

### 1. Download Articles via API

Download specific articles:

```bash
python3 download_wikipedia_articles.py \
    --titles "Quantum mechanics" "Machine learning" "Ancient Rome" \
    --output articles.json
```

Download from a list file:

```bash
python3 download_wikipedia_articles.py \
    --file ../data/article_lists/wikipedia_100.txt \
    --output wikipedia_100_articles.json
```

### 2. Download CirrusSearch Dump (Bulk Data)

Download and extract latest dump:

```bash
python3 download_cirrussearch_dump.py \
    --type content \
    --extract \
    --max-articles 10000 \
    --output-json wikipedia_bulk.json
```

Extract specific articles from dump:

```bash
python3 download_cirrussearch_dump.py \
    --type content \
    --extract \
    --title-file ../data/article_lists/wikipedia_1000.txt \
    --output-json wikipedia_1000_articles.json
```

**Note:** CirrusSearch dumps are large (30-40 GB compressed). Use `--max-size` to limit download:

```bash
python3 download_cirrussearch_dump.py \
    --type content \
    --max-size 5  # Max 5 GB
```

### 3. Index Articles into Vector Database

Index downloaded articles:

```bash
python3 index_wikipedia.py \
    --articles ../data/article_lists/wikipedia_100.txt \
    --library-name "Wikipedia 100" \
    --cohere-key YOUR_KEY \
    --api-url http://localhost:8000
```

Advanced options:

```bash
python3 index_wikipedia.py \
    --articles ../data/article_lists/wikipedia_1000.txt \
    --library-name "Wikipedia 1000" \
    --library-description "1000 curated Wikipedia articles" \
    --chunk-size 512 \
    --chunk-overlap 50 \
    --api-url http://localhost:8000 \
    --cohere-key YOUR_KEY
```

### 4. Resume Interrupted Indexing

The indexing script automatically saves progress to `wikipedia_indexing_progress.json`. If interrupted, simply rerun the same command and it will resume from the last checkpoint:

```bash
# First run - indexes articles 1-547, then crashes
python3 index_wikipedia.py --articles wikipedia_1000.txt ...

# Second run - resumes from article 548
python3 index_wikipedia.py --articles wikipedia_1000.txt ...
```

To force restart from beginning:

```bash
python3 index_wikipedia.py \
    --articles wikipedia_1000.txt \
    --no-resume \
    ...
```

## Curated Article Lists

### `wikipedia_100.txt`
- **Articles:** 100
- **Categories:**
  - Science (30): Physics, Biology, Chemistry
  - Technology (20): Computer Science, AI, Engineering
  - History (20): Ancient, Modern, Figures
  - Arts (15): Visual Arts, Literature, Music
  - Philosophy (10): Key concepts and thinkers
  - Geography (5): Earth sciences
- **Use case:** Quick demo, testing
- **Indexing time:** ~15-20 minutes
- **Total chunks:** ~5,000
- **Total vectors:** ~5,000

### `wikipedia_1000.txt`
- **Articles:** 1,000
- **Categories:**
  - Science & Technology (350): Physics, Chemistry, Biology, Computer Science, Engineering
  - History & Society (250): Ancient, Medieval, Modern, Contemporary
  - Arts & Culture (200): Visual Arts, Literature, Music, Film
  - Mathematics & Logic (100): Pure, Applied, Famous Mathematicians
  - Philosophy & Religion (100): Western, Eastern, Key Concepts
- **Use case:** Full demo, production testing
- **Indexing time:** ~3-4 hours
- **Total chunks:** ~50,000
- **Total vectors:** ~50,000

## Script Options Reference

### `index_wikipedia.py`

```
Options:
  -a, --articles FILE           Article list file (required)
  -l, --library-name NAME       Library name (default: Wikipedia)
  -d, --library-description DESC Library description
  --api-url URL                 Vector DB API URL (default: http://localhost:8000)
  --cohere-key KEY              Cohere API key
  --chunk-size N                Chunk size in characters (default: 512)
  --chunk-overlap N             Chunk overlap (default: 50)
  --progress-file FILE          Progress file for resuming
  --no-resume                   Don't resume from checkpoint
```

### `download_and_index_wikipedia.sh`

```
Usage:
  ./download_and_index_wikipedia.sh <preset> [options]
  ./download_and_index_wikipedia.sh custom <file> [options]

Presets:
  wikipedia_100      Index 100 curated articles
  wikipedia_1000     Index 1000 curated articles

Options:
  --api-url URL         Vector DB API URL
  --cohere-key KEY      Cohere API key
  --library-name NAME   Library name
  --chunk-size N        Chunk size
  --chunk-overlap N     Chunk overlap
  --no-resume          Don't resume from checkpoint

Environment Variables:
  COHERE_API_KEY       Cohere API key
  VECTOR_DB_API_URL    Vector DB API URL
```

## Performance & Rate Limits

### Wikipedia API
- **Rate limit:** No official limit, but be respectful
- **Recommended delay:** 0.1 seconds between requests (default)
- **Throughput:** ~4-5 articles/minute

### Cohere API
- **Free tier:** 100 API calls/minute
- **Batch size:** 96 texts per call (default)
- **Typical usage:**
  - 100 articles ≈ 5,000 chunks ≈ 55 API calls ≈ ~1 minute
  - 1,000 articles ≈ 50,000 chunks ≈ 520 API calls ≈ ~6 minutes

### Overall Indexing Time

**Factors:**
1. Wikipedia API: ~4 articles/minute (bottleneck for small datasets)
2. Cohere API: ~100 calls/minute (bottleneck for large datasets)
3. Vector DB API: Very fast (not a bottleneck)

**Estimates:**
- 100 articles: ~15-20 minutes (Wikipedia API limited)
- 1,000 articles: ~3-4 hours (Cohere API limited at free tier)
- 10,000 articles: ~30-40 hours (Cohere API limited)

## Troubleshooting

### "Cohere API key not found"

Set the environment variable:

```bash
export COHERE_API_KEY='your-key-here'
```

Or pass directly:

```bash
COHERE_API_KEY='your-key' ./download_and_index_wikipedia.sh wikipedia_100
```

### "Vector DB API not reachable"

Make sure the Vector DB is running:

```bash
# Check if running
curl http://localhost:8000/health

# Start if not running
docker-compose up -d
```

### "Rate limit exceeded"

**Wikipedia:** Increase delay between requests:

```python
python3 download_wikipedia_articles.py --delay 0.5 ...
```

**Cohere:** Wait for rate limit window to reset (1 minute) or upgrade to paid tier.

### "Article not found"

Some article titles may have changed or been renamed. Check Wikipedia directly:
- Ensure exact title (case-sensitive, spaces matter)
- Check for redirects
- Try variations: "USA" vs "United States"

### Resuming Failed Indexing

Progress is saved automatically. Common scenarios:

```bash
# Network error at article 547
# Just rerun - it will resume from 548
python3 index_wikipedia.py --articles wikipedia_1000.txt ...

# Want to see failed articles
cat wikipedia_indexing_progress.json | jq '.failed_articles'

# Retry only failed articles
cat wikipedia_indexing_progress.json | jq -r '.failed_articles[]' > failed.txt
python3 index_wikipedia.py --articles failed.txt --library-name "Retries" ...
```

## Advanced Usage

### Custom Chunking Strategy

Modify chunk size for different use cases:

```bash
# Smaller chunks (better precision, more chunks)
python3 index_wikipedia.py --chunk-size 256 --chunk-overlap 25 ...

# Larger chunks (more context, fewer chunks)
python3 index_wikipedia.py --chunk-size 1024 --chunk-overlap 100 ...
```

### Parallel Indexing

For very large datasets, split into batches and run in parallel:

```bash
# Split article list into batches
split -l 100 wikipedia_1000.txt batch_

# Run in parallel (be careful with rate limits!)
python3 index_wikipedia.py --articles batch_aa ... &
python3 index_wikipedia.py --articles batch_ab ... &
# ... etc
```

### Using Different Embedding Models

Modify `index_wikipedia.py` to use different Cohere models:

```python
# In generate_embeddings():
payload = {
    "texts": batch,
    "model": "embed-multilingual-v3.0",  # For non-English
    "input_type": "search_document",
    "embedding_types": ["float"]
}
```

Available models:
- `embed-english-v3.0`: Best for English (1024 dims)
- `embed-multilingual-v3.0`: 100+ languages (1024 dims)
- `embed-english-light-v3.0`: Faster, smaller (384 dims)

## Integration with Phase 11 (Temporal)

The indexing script is designed to integrate with Temporal workflows (Phase 11 of the plan):

```python
# Wikipedia Indexing Workflow (Temporal)
@workflow
class WikipediaIndexingWorkflow:
    async def run(self, article_list: List[str], library_id: str):
        for article_title in article_list:
            # Each article is a separate activity
            await workflow.execute_activity(
                index_article_activity,
                args=[article_title, library_id],
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=RetryPolicy(maximum_attempts=3)
            )
```

This provides:
- **Durability:** Resume from any point
- **Observability:** Track progress in Temporal UI
- **Error handling:** Automatic retries with backoff
- **Cancellation:** Stop long-running workflows

## Examples

See [`../examples/wikipedia_queries.py`](../examples/wikipedia_queries.py) for example semantic searches over indexed Wikipedia articles.

```bash
# Run example queries
python3 ../examples/wikipedia_queries.py

# Interactive search
python3 ../examples/wikipedia_queries.py --interactive

# Single query
python3 ../examples/wikipedia_queries.py --query "quantum mechanics"
```

## Contributing

To add more curated article lists:

1. Create a new file in `../data/article_lists/`
2. Add article titles (one per line)
3. Comments start with `#`
4. Organize by categories with comment headers

Example:

```text
# My Custom List - Science Fiction

# Classic Authors
Isaac Asimov
Arthur C. Clarke
Philip K. Dick

# Modern Authors
Neal Stephenson
Ted Chiang
```

## Resources

- **Wikipedia API Documentation:** https://www.mediawiki.org/wiki/API:Main_page
- **CirrusSearch Documentation:** https://www.mediawiki.org/wiki/Extension:CirrusSearch
- **Cohere Embeddings API:** https://docs.cohere.com/reference/embed
- **Wikimedia Downloads:** https://dumps.wikimedia.org/

## License

These scripts are part of the Vector Database project and are provided as examples for educational purposes.
