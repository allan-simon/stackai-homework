#!/bin/bash
#
# Download and index Wikipedia articles - Simple wrapper script
#
# Usage:
#   ./download_and_index_wikipedia.sh wikipedia_100    # Index 100 articles
#   ./download_and_index_wikipedia.sh wikipedia_1000   # Index 1000 articles
#   ./download_and_index_wikipedia.sh custom my_articles.txt  # Custom list
#

set -e

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="$SCRIPT_DIR/../data"
ARTICLE_LISTS_DIR="$DATA_DIR/article_lists"

# Default values
API_URL="${VECTOR_DB_API_URL:-http://localhost:8000}"
COHERE_KEY="${COHERE_API_KEY}"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Helper functions
print_info() {
    echo -e "${BLUE}ℹ${NC} $1"
}

print_success() {
    echo -e "${GREEN}✓${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}⚠${NC} $1"
}

print_error() {
    echo -e "${RED}✗${NC} $1"
}

# Check dependencies
check_dependencies() {
    print_info "Checking dependencies..."

    if ! command -v python3 &> /dev/null; then
        print_error "python3 not found. Please install Python 3."
        exit 1
    fi

    if ! python3 -c "import requests" &> /dev/null; then
        print_error "requests library not found. Install with: pip install requests"
        exit 1
    fi

    print_success "Dependencies OK"
}

# Check API key
check_api_key() {
    if [ -z "$COHERE_KEY" ]; then
        print_error "Cohere API key not found."
        echo ""
        echo "Set the COHERE_API_KEY environment variable:"
        echo "  export COHERE_API_KEY='your-key-here'"
        echo ""
        echo "Or pass it as an argument:"
        echo "  COHERE_API_KEY='your-key' $0 $@"
        echo ""
        echo "Get a free API key at: https://cohere.com"
        exit 1
    fi

    print_success "Cohere API key found"
}

# Check if Vector DB API is running
check_api() {
    print_info "Checking Vector DB API at $API_URL..."

    if curl -s -f -o /dev/null "$API_URL/health" 2>/dev/null; then
        print_success "Vector DB API is running"
    else
        print_error "Vector DB API not reachable at $API_URL"
        echo ""
        echo "Make sure the Vector DB is running:"
        echo "  docker-compose up -d"
        echo ""
        echo "Or set VECTOR_DB_API_URL to the correct URL:"
        echo "  export VECTOR_DB_API_URL='http://your-server:8000'"
        exit 1
    fi
}

# Show usage
show_usage() {
    cat << EOF
$(print_info "Wikipedia Indexing Script")

Download and index Wikipedia articles into the Vector Database.

Usage:
  $0 <preset> [options]
  $0 custom <article-list-file> [options]

Presets:
  wikipedia_100     Index 100 curated articles (quick demo, ~15 minutes)
  wikipedia_1000    Index 1000 curated articles (full demo, ~3-4 hours)

Custom:
  custom <file>     Index articles from custom list file

Options:
  --api-url URL         Vector DB API URL (default: http://localhost:8000)
  --cohere-key KEY      Cohere API key (or set COHERE_API_KEY env var)
  --library-name NAME   Library name (default: based on preset)
  --chunk-size N        Chunk size in characters (default: 512)
  --chunk-overlap N     Chunk overlap (default: 50)
  --no-resume          Don't resume from checkpoint

Environment Variables:
  COHERE_API_KEY       Cohere API key
  VECTOR_DB_API_URL    Vector DB API URL

Examples:
  # Index 100 articles with default settings
  $0 wikipedia_100

  # Index 1000 articles with custom API URL
  VECTOR_DB_API_URL=http://remote:8000 $0 wikipedia_1000

  # Index custom article list
  $0 custom my_articles.txt --library-name "My Collection"

  # Resume interrupted indexing
  $0 wikipedia_1000  # Automatically resumes from last checkpoint

Notes:
  - Progress is automatically saved and can be resumed
  - Failed articles are tracked and reported at the end
  - Respect rate limits for Wikipedia and Cohere APIs
  - Cohere free tier: 100 API calls/minute

EOF
}

# Main script
main() {
    if [ $# -eq 0 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
        show_usage
        exit 0
    fi

    local preset="$1"
    shift

    local article_file=""
    local library_name=""
    local library_description=""
    local extra_args=()

    # Determine article file and library name based on preset
    case "$preset" in
        wikipedia_100)
            article_file="$ARTICLE_LISTS_DIR/wikipedia_100.txt"
            library_name="Wikipedia 100"
            library_description="100 curated Wikipedia articles across diverse topics"
            ;;
        wikipedia_1000)
            article_file="$ARTICLE_LISTS_DIR/wikipedia_1000.txt"
            library_name="Wikipedia 1000"
            library_description="1000 curated Wikipedia articles covering science, history, arts, and philosophy"
            ;;
        custom)
            if [ $# -eq 0 ]; then
                print_error "Custom preset requires article list file"
                echo ""
                show_usage
                exit 1
            fi
            article_file="$1"
            shift
            library_name="Custom Wikipedia Collection"
            library_description="Custom collection of Wikipedia articles"
            ;;
        *)
            print_error "Unknown preset: $preset"
            echo ""
            show_usage
            exit 1
            ;;
    esac

    # Check if article file exists
    if [ ! -f "$article_file" ]; then
        print_error "Article list file not found: $article_file"
        exit 1
    fi

    # Parse additional arguments
    while [ $# -gt 0 ]; do
        case "$1" in
            --api-url)
                API_URL="$2"
                shift 2
                ;;
            --cohere-key)
                COHERE_KEY="$2"
                shift 2
                ;;
            --library-name)
                library_name="$2"
                shift 2
                ;;
            *)
                extra_args+=("$1")
                shift
                ;;
        esac
    done

    # Print banner
    echo ""
    echo "======================================"
    echo "  Wikipedia Indexing Script"
    echo "======================================"
    echo ""

    # Run checks
    check_dependencies
    check_api_key
    check_api

    # Count articles
    local article_count=$(grep -v '^#' "$article_file" | grep -v '^$' | wc -l)

    echo ""
    print_info "Configuration:"
    echo "  Article list: $article_file"
    echo "  Article count: $article_count"
    echo "  Library name: $library_name"
    echo "  API URL: $API_URL"
    echo ""

    # Estimate time
    local estimated_minutes=$((article_count / 4))
    print_info "Estimated time: ~$estimated_minutes minutes"
    echo ""

    # Confirm
    read -p "$(echo -e ${BLUE})Continue? [Y/n]$(echo -e ${NC}) " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Nn]$ ]]; then
        print_info "Cancelled"
        exit 0
    fi

    # Step 1: Download articles
    local articles_json="$DATA_DIR/${preset}_articles.json"

    if [ -f "$articles_json" ]; then
        print_info "Articles already downloaded: $articles_json"
        read -p "$(echo -e ${YELLOW})Re-download? [y/N]$(echo -e ${NC}) " -n 1 -r
        echo
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            print_info "Downloading articles..."
            python3 "$SCRIPT_DIR/download_wikipedia_articles.py" \
                --file "$article_file" \
                --output "$articles_json" \
                --output-dir "$DATA_DIR"
        fi
    else
        print_info "Step 1/2: Downloading articles..."
        echo ""
        python3 "$SCRIPT_DIR/download_wikipedia_articles.py" \
            --file "$article_file" \
            --output "$(basename $articles_json)" \
            --output-dir "$DATA_DIR"

        if [ $? -ne 0 ]; then
            print_error "Download failed"
            exit 1
        fi
        print_success "Articles downloaded to $articles_json"
    fi

    echo ""

    # Step 2: Index articles
    print_info "Step 2/2: Indexing articles into Vector DB..."
    echo ""

    python3 "$SCRIPT_DIR/index_wikipedia.py" \
        --articles-json "$articles_json" \
        --library-name "$library_name" \
        --library-description "$library_description" \
        --api-url "$API_URL" \
        --cohere-key "$COHERE_KEY" \
        "${extra_args[@]}"

    local exit_code=$?

    echo ""
    if [ $exit_code -eq 0 ]; then
        print_success "Indexing completed successfully!"
        print_info "Articles JSON saved at: $articles_json"
    else
        print_error "Indexing failed with exit code $exit_code"
        exit $exit_code
    fi
}

# Run main
main "$@"
