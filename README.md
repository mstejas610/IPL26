# IPL 2026 Pulse

A production-style IPL 2026 data pipeline and static analytics dashboard built to turn noisy cricket sources into a clean, queryable ball-by-ball season archive.

This project combines backend data engineering, source-fallback scraping, validation, analytics computation, and a framework-free frontend. The result is a live-feeling dashboard backed by reproducible local scrape snapshots rather than hand-curated data.

## Why This Project Stands Out

- Built a multi-source scraper with ordered fallback logic instead of depending on a single brittle provider.
- Normalized inconsistent upstream payloads into one delivery schema with explicit null preservation.
- Added data integrity checks for duplicate deliveries, overs sanity, ball sanity, and output shape.
- Computed higher-level cricket analytics such as phase splits, pressure, impact, economy, and strike rate.
- Exposed the dataset through a lightweight static dashboard and exportable JSON and CSV artifacts.
- Automated daily refreshes with cron support, rotating logs, incremental match caching, and snapshots.

## What It Does

`IPL 2026 Pulse` ingests IPL match data and attempts ball-by-ball recovery through a layered fetch strategy:

1. ESPN hidden JSON APIs for true ball-by-ball data.
2. Playwright network interception when direct ESPN access is blocked.
3. CricAPI for match discovery and scorecard-level fallback.
4. HTML scraping as a final placeholder fallback.

The pipeline then:

- normalizes all deliveries into a central schema
- validates match and ball-level integrity
- computes season and player analytics
- writes `data/season.json`, `ipl_2026_ball_by_ball.csv`, and reproducible snapshots
- powers a static dashboard in `index.html` + `app.js`

## Architecture

```text
scraper/
├── analytics/engine.py      analytics and derived metrics
├── fetch/
│   ├── espn.py              primary true BnB source
│   ├── browser.py           Playwright network-intercept fallback
│   ├── cricapi.py           discovery + scorecard fallback
│   └── fallback_html.py     placeholder last-resort scraper
├── normalize/ball.py        schema mapping + integrity validators
├── store/json_writer.py     JSON, CSV, cache, and snapshot writers
└── pipeline.py              fetch -> normalize -> validate -> analyze -> store
```

Core entry point:

- `ipl_2026_scraper.py` for CLI execution and runtime logging

Frontend:

- `index.html`, `app.js`, `styles.css`

Key outputs:

- `data/season.json` as the dashboard data source
- `ipl_2026_ball_by_ball.csv` for analysis/export

## Engineering Highlights

### Resilient ingestion

- Multi-source fallback strategy with source-level logging
- Browser circuit breaker after consecutive failures
- Graceful degradation when optional Playwright support is unavailable
- Incremental per-match caching to avoid re-fetching completed work

### Data quality

- Unique match ID validation
- Delivery uniqueness checks for both ball-by-ball and scorecard-level rows
- T20 overs sanity and ball sanity validation
- Strict rule to preserve missing upstream values instead of fabricating data

### Analytics layer

- Powerplay, middle overs, and death overs breakdown
- Dot-ball analysis
- Pressure and impact metrics
- Economy rate and strike rate leaderboards
- Team summaries and match-level aggregates

### Operational polish

- Daily cron install script
- Rotating logs under `logs/`
- Snapshot history for reproducibility
- `make` targets for scrape, validate, serve, and test workflows

## Local Run

### Requirements

- Python 3
- Node.js for `node --check app.js`
- `CRICKETDATA_API_KEY` in `.env`
- Optional: `playwright` plus Chromium for browser fallback

Example `.env`:

```bash
CRICKETDATA_API_KEY=your_api_key_here
```

Install browser support only if you want the Playwright fallback:

```bash
pip install playwright
playwright install chromium
```

## Commands

```bash
make scrape                 # auto fallback: ESPN -> Browser -> CricAPI -> HTML
make dry-run                # fetch + validate without writing outputs
make espn                   # force ESPN
make browser                # force browser intercept
make cricapi                # force CricAPI
make match ID=<match_id>    # scrape one match
make serve                  # local server on :8000
make lint                   # Python + JS syntax checks
make test                   # pytest suite
make cron                   # install daily cron job
```

Direct CLI examples:

```bash
python3 ipl_2026_scraper.py
python3 ipl_2026_scraper.py --dry-run
python3 ipl_2026_scraper.py --source espn
python3 ipl_2026_scraper.py --match <id>
python3 ipl_2026_scraper.py --espn-series-id 1410320
```

## Frontend Dashboard

The dashboard is intentionally framework-free. It reads local snapshot data and presents:

- season summary cards
- match listings and filters
- ball-by-ball search
- batting, bowling, and dot-ball leaderboards
- phase and impact analytics
- downloadable JSON and CSV artifacts

Run it locally with:

```bash
make serve
```

Then open `http://localhost:8000`.

## Validation

This repository includes automated checks for both code and data outputs.

```bash
make lint
make test
```

Current status at push time:

- `make lint` passed
- `make test` passed with 40/40 tests

## Recruiter Notes

This project demonstrates:

- practical data engineering
- scraper reliability under unstable upstream sources
- schema design and normalization
- defensive validation
- analytics feature development
- frontend product thinking without depending on a framework
- developer-experience details like automation, logs, snapshots, and reproducible outputs

If you are reviewing this as portfolio work, the strongest signal is not just that it scrapes IPL data. It is that the system is structured like a small production pipeline with fallbacks, observability, testing, and a user-facing analytics layer.

## Next Improvements

- deploy the dashboard with scheduled refreshes
- add screenshots or a short demo GIF to the README
- finish the HTML fallback scraper
- add richer match-comparison and player-trend views
