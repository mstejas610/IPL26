# Repository Guidelines

## Project Structure & Module Organization

This repository is a multi-source IPL data scraper pipeline and static dashboard.

**Core entry point:**

- `ipl_2026_scraper.py`
  CLI entry point. Delegates to the modular pipeline. Supports `--dry-run`, `--match <id>`, `--source <auto|espn|browser|cricapi|html>`, `--espn-series-id <id>`, and `--force` (bypass incremental cache).

**Modular pipeline (`scraper/`):**

```
scraper/
├── analytics/
│   └── engine.py         # Phase breakdown, pressure, impact, economy, strike rate
├── fetch/
│   ├── browser.py        # Priority 1.5: Playwright network-intercept (BrowserSession)
│   ├── cricapi.py        # Priority 2: match discovery + scorecard fallback
│   ├── espn.py           # Priority 1: true ball-by-ball via hidden JSON APIs
│   └── fallback_html.py  # Priority 3: HTML scraping (placeholder)
├── normalize/
│   └── ball.py           # Central schema mapping + integrity validators
├── store/
│   └── json_writer.py    # JSON, CSV, snapshot, and cache writers
└── pipeline.py           # Orchestrator: fetch → normalize → validate → analytics → store
```

**Data outputs:**

- `data/season.json` — primary frontend data source (consumed by app.js), includes analytics
- `data/raw/` — cached raw API responses per match (debugging/reprocessing)
- `data/matches/` — incremental per-match cache (skip re-fetch on subsequent runs)
- `data/snapshots/` — versioned daily snapshots for reproducibility
- `ipl_2026_ball_by_ball.csv` — flattened dataset for analysis

**Frontend (framework-free static):**

- `index.html`, `app.js`, `styles.css`
- `assets/logos/` — local IPL/team logo files

**Infrastructure:**

- `install_ipl26_cron.sh` — daily cron job with logging
- `Makefile` — all project commands
- `tests/` — unit + data validation tests (pytest)
- `logs/` — scraper execution logs (auto-rotated)

## Multi-Source Strategy

The pipeline uses a 4-layer fallback strategy per match:

| Priority | Source | What it provides |
|----------|--------|------------------|
| 1 | ESPN hidden JSON APIs | True ball-by-ball (over, ball, runs, extras, dot balls) |
| 1.5 | Headless browser (Playwright) | Network-intercepted ESPN JSON (same data, works when API is blocked) |
| 2 | CricAPI / CricketData | Match discovery + scorecard-level batting entries |
| 3 | HTML scraping | Last resort (placeholder, not yet implemented) |

Playwright is **optional** — if not installed, the pipeline skips the browser layer silently.

**Robustness features:**

- **Circuit breaker**: Browser layer skips after 3 consecutive failures (resets on success)
- **BrowserSession reuse**: Single Chromium instance across all matches in a run
- **Incremental caching**: Already-processed matches are loaded from `data/matches/` cache
- **`--force` flag**: Bypass incremental cache and re-fetch all matches

## Build, Test, and Development Commands

Use `make <target>` for common operations:

- `make scrape` — Full auto scrape (ESPN → Browser → CricAPI → HTML fallback)
- `make espn` — Force ESPN source only
- `make browser` — Force headless browser (Playwright network intercept)
- `make cricapi` — Force CricAPI source only
- `make dry-run` — Fetch + validate without writing files
- `make match ID=<match_id>` — Scrape a single match by ID
- `make serve` — Start local dev server on port 8000
- `make lint` — Check all Python + JS syntax
- `make test` — Run pytest suite
- `make clean` — Remove generated files (keeps raw cache)
- `make cron` — Install daily cron job

Or run directly:

```bash
python3 ipl_2026_scraper.py                          # auto fallback
python3 ipl_2026_scraper.py --source espn             # ESPN only
python3 ipl_2026_scraper.py --source browser          # headless browser
python3 ipl_2026_scraper.py --source cricapi           # CricAPI only
python3 ipl_2026_scraper.py --dry-run                 # validate without writing
python3 ipl_2026_scraper.py --match <id>              # single match
python3 ipl_2026_scraper.py --espn-series-id 1410320  # provide ESPN series ID
python3 -m pytest tests/ -v                           # run tests
```

## Coding Style & Naming Conventions

Use 4-space indentation in Python and 2-space indentation in HTML/CSS/JS files. Prefer descriptive `snake_case` for Python identifiers and `camelCase` for JavaScript variables and functions. Keep frontend code framework-free.

**Data handling rules (critical):**

- Never fabricate missing fields — if a provider returns `null`, preserve it.
- Add explicit fallback handling in UI (don't silently ignore missing data).
- Centralize schema mapping via `normalize_delivery()` and `normalize_espn_delivery()` in `scraper/normalize/ball.py`.

## Testing Guidelines

Run tests with:

```bash
make test
# or: python3 -m pytest tests/ -v
```

Tests cover:

- **Unit tests**: `normalize_delivery`, `normalize_espn_delivery`, `infer_bowling_team`, `summarize_players`
- **Data integrity validators**: unique match IDs, overs sanity, delivery uniqueness (both BnB and scorecard), ball-level sanity
- **Output validation**: `season.json` schema checks, CSV header and content validation

Minimum validation for any change:

- `make lint` (all Python + JS syntax)
- `make test` (full test suite)
- Refresh the site and verify `season.json` renders correctly

## Data Integrity Guarantees

The pipeline enforces:

1. **Unique match IDs** — duplicates detected and logged
2. **Overs sanity** — innings claiming >20 overs flagged (T20 format)
3. **Delivery uniqueness** — true BnB keyed on `(match, innings, over, ball)`; scorecard-level keyed on description
4. **Ball sanity** — over ≤ 20, ball ≤ 6, high off-bat runs flagged
5. **Idempotency** — safe overwrites; snapshots preserve history
6. **Rate limiting** — 1s delay for CricAPI, 1.5s for ESPN; 3× retry with exponential backoff
7. **Graceful degradation** — failed sources are logged; remaining sources are tried

## Logging

All scraper runs are logged to `logs/scraper.log`:

- Run timestamps and duration
- Source used per match (ESPN vs CricAPI vs HTML)
- Matches discovered, processed, and failed
- Data integrity warnings
- API errors and retries

Logs auto-rotate at 2 MB with 5 backups retained.

## Commit & Pull Request Guidelines

Use short, imperative commit messages:

- `Add ESPN ball-by-ball source`
- `Fix duplicate delivery detection`

Pull requests should include:

- Summary of the change
- Provider or data-shape assumptions
- Screenshots for frontend updates
- Notes on whether `season.json` changed intentionally

## Security & Configuration

Store API credentials in `.env` and never hardcode secrets. Expected env vars:

- `CRICKETDATA_API_KEY` — CricAPI key (required)

Optional dependency:

- `playwright` + Chromium — for headless browser fallback (`pip install playwright && playwright install chromium`)

The `.env` file must not be committed to version control.
