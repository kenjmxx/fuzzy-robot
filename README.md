# HLTV Parser

Parser for collecting HLTV.org match metadata for Top-50 CS2 teams.

## Overview

This tool scrapes and stores comprehensive match metadata from HLTV.org for teams that were in the Top-50 rankings during 2025. Data is stored in Supabase (PostgreSQL) with support for resumable scraping, rate limiting, and Cloudflare bypass via FlareSolverr.

## Features

- **Weekly Rankings Scraper**: Collects Top-50 team rankings for each week
- **Results Scraper**: Gathers match history from team pages
- **Match Details Scraper**: Extracts full match info including players, veto, maps, and demo links
- **Cloudflare Bypass**: Uses FlareSolverr for reliable page fetching
- **Resumable Operations**: Progress tracking allows resuming interrupted scrapes
- **Rate Limiting**: Configurable delays and concurrent request limits
- **Structured Logging**: JSON-formatted logs for production monitoring

## Requirements

- Python 3.10+
- FlareSolverr instance
- Supabase project

## Installation

### Using pip

```bash
pip install -r requirements.txt
```

### Using Docker

```bash
docker-compose up -d flaresolverr
docker-compose build hltv-parser
```

## Configuration

Copy `.env.example` to `.env` and configure:

```bash
cp .env.example .env
```

Required variables:
- `SUPABASE_URL`: Your Supabase project URL
- `SUPABASE_KEY`: Supabase service role key

Optional variables:
- `FLARESOLVERR_URL`: FlareSolverr endpoint (default: `http://localhost:8191/v1`)
- `REQUEST_DELAY_MIN`/`REQUEST_DELAY_MAX`: Delay range between requests (default: 2-5 seconds)
- `MAX_CONCURRENT_REQUESTS`: Max parallel requests (default: 5)
- `TARGET_YEAR`: Year to scrape (default: 2025)

## Database Setup

Run the migration to create tables:

```bash
# Via Supabase Dashboard SQL Editor
# Copy contents of migrations/001_initial_schema.sql

# Or via psql
psql $DATABASE_URL < migrations/001_initial_schema.sql
```

## Usage

### CLI Commands

```bash
# Scrape weekly rankings
python -m src.main rankings --year 2025

# Scrape results for a specific team
python -m src.main results --team 4608

# Scrape results for all teams
python -m src.main results --all

# Scrape match details
python -m src.main matches

# Scrape a specific match
python -m src.main matches --match 2371234

# Run full pipeline
python -m src.main pipeline

# View statistics
python -m src.main stats

# Export to JSONL
python -m src.main export --output ./exports

# Retry failed matches
python -m src.main retry-failed
```

### Docker

```bash
# Start FlareSolverr
docker-compose up -d flaresolverr

# Run full pipeline
docker-compose run hltv-parser pipeline

# Run specific command
docker-compose run hltv-parser rankings --year 2025
```

## Data Schema

### Tables

| Table | Description |
|-------|-------------|
| `teams` | Team information (ID, name, URL) |
| `players` | Player information |
| `events` | Tournament/event details |
| `matches` | Match metadata including veto, maps, demo URL |
| `match_participants` | Teams in each match with rank at match date |
| `match_players` | Players in each match with stand-in flag |
| `team_rankings` | Weekly Top-50 rankings |
| `scraping_progress` | Progress tracking for resumable scraping |
| `failed_matches_log` | Failed scrape attempts for retry |

### Key Fields

**matches**:
- `match_id`: HLTV match ID (primary key)
- `veto_data`: JSONB with pick/ban sequence
- `maps`: JSONB with map results and scores
- `demo_url`: Direct link to demo download
- `has_demo`: Boolean flag for demo availability

**match_participants**:
- `team_rank_at_match`: Team's ranking at match date
- `match_type`: `Top50_vs_Top50` or `Top50_vs_Other`

## Architecture

```
src/
├── config.py           # Configuration management
├── db/
│   ├── models.py       # Pydantic models
│   └── supabase_client.py  # Database operations
├── http/
│   └── flaresolverr.py # HTTP client with Cloudflare bypass
├── scrapers/
│   ├── base.py         # Base scraper class
│   ├── rankings.py     # Weekly rankings scraper
│   ├── results.py      # Team results page scraper
│   └── matches.py      # Match details scraper
├── utils/
│   ├── logging.py      # Structured logging setup
│   └── retry.py        # Retry logic utilities
└── main.py             # CLI and orchestrator
```

## Scraping Pipeline

1. **Step 0 - Rankings**: Scrape all weekly rankings for target year to identify Top-50 teams
2. **Step 1 - Results**: For each team, scrape results pages to get match IDs
3. **Step 2 - Match Details**: For each match, scrape full details (players, veto, maps, demo)

## Error Handling

- Failed matches are logged to `failed_matches_log` table and local `failed_matches.log`
- Use `retry-failed` command to retry failed scrapes
- Rate limit errors (HTTP 429) trigger exponential backoff
- Progress is saved after each page for resumable operations

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Type checking
mypy src

# Linting
ruff check src

# Formatting
black src
```

## License

MIT
