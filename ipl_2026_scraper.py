"""
IPL 2026 Scraper — Production-ready multi-source pipeline.

Fetches IPL 2026 match + ball-by-ball data using a 3-layer source strategy:
  Priority 1: ESPN hidden JSON APIs (true ball-by-ball)
  Priority 2: CricAPI (match discovery + scorecard fallback)
  Priority 3: HTML scraping (placeholder for future)

Usage:
    python3 ipl_2026_scraper.py                          # auto (ESPN → CricAPI → HTML)
    python3 ipl_2026_scraper.py --dry-run                # validate without writing
    python3 ipl_2026_scraper.py --match <id>             # scrape a single match
    python3 ipl_2026_scraper.py --source espn            # force ESPN only
    python3 ipl_2026_scraper.py --source cricapi          # force CricAPI only
    python3 ipl_2026_scraper.py --espn-series-id 1410320  # provide ESPN series ID
"""

import argparse
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent
LOG_DIR = ROOT_DIR / "logs"
CRON_TAG = "# IPL26_DAILY_SCRAPER"

# ---------------------------------------------------------------------------
# Env & API key
# ---------------------------------------------------------------------------


def load_env_file():
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def get_api_key():
    load_env_file()
    api_key = os.environ.get("CRICKETDATA_API_KEY")
    if not api_key:
        raise RuntimeError("CRICKETDATA_API_KEY is missing from .env or environment.")
    return api_key


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("ipl26_scraper")


def setup_logging():
    """Configure dual-output logging: console (INFO) + rotating file (DEBUG)."""
    LOG_DIR.mkdir(exist_ok=True)
    logger.setLevel(logging.DEBUG)

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(logging.Formatter("%(levelname)s  %(message)s"))
    logger.addHandler(console)

    log_file = LOG_DIR / "scraper.log"
    file_handler = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s")
    )
    logger.addHandler(file_handler)


# ---------------------------------------------------------------------------
# Cron management
# ---------------------------------------------------------------------------


def remove_own_cron():
    try:
        current = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, check=False,
        )
        if current.returncode not in (0, 1):
            logger.warning("Failed reading crontab: %s", current.stderr.strip())
            return

        lines = [line for line in current.stdout.splitlines() if CRON_TAG not in line]
        new_content = "\n".join(lines).strip()
        if new_content:
            new_content += "\n"

        subprocess.run(["crontab", "-"], input=new_content, text=True, check=True)
        logger.info("Removed IPL26 cron entry (season complete).")
    except Exception as exc:
        logger.error("Failed removing cron entry: %s", exc)


# ---------------------------------------------------------------------------
# Re-exports for backward compatibility (used by tests & old imports)
# ---------------------------------------------------------------------------

from scraper.normalize.ball import (
    normalize_delivery,
    infer_bowling_team,
    validate_match_ids,
    validate_overs_sanity,
    validate_delivery_uniqueness as detect_duplicate_deliveries,
    CSV_FIELDS,
)
from scraper.fetch.cricapi import build_match_metadata
from scraper.store.json_writer import write_json, write_csv


def summarize_players(rows, player_key, stat_key):
    """Re-export from pipeline for backward compatibility."""
    from scraper.pipeline import summarize_players as _sp
    return _sp(rows, player_key, stat_key)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Fetch IPL 2026 data using multi-source pipeline."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and validate data without writing output files.",
    )
    parser.add_argument(
        "--match",
        type=str,
        default=None,
        help="Scrape a single match by its CricAPI ID.",
    )
    parser.add_argument(
        "--source",
        choices=["auto", "espn", "browser", "cricapi", "html"],
        default="auto",
        help="Force a specific data source (default: auto fallback).",
    )
    parser.add_argument(
        "--espn-series-id",
        type=str,
        default=None,
        help="ESPN series ID to speed up ball-by-ball lookups.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass incremental cache and re-fetch all matches.",
    )
    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(argv=None):
    args = parse_args(argv)
    setup_logging()

    logger.info("=" * 60)
    logger.info(
        "IPL 2026 scraper started at %s",
        datetime.now(timezone.utc).isoformat(),
    )
    logger.info("Source strategy: %s", args.source)
    if args.dry_run:
        logger.info("DRY RUN — no files will be written")
    if args.match:
        logger.info("Single-match mode: %s", args.match)

    try:
        api_key = get_api_key()
    except RuntimeError as exc:
        logger.error(str(exc))
        return 1

    from scraper.pipeline import run_pipeline

    exit_code = run_pipeline(
        api_key=api_key,
        dry_run=args.dry_run,
        single_match_id=args.match,
        source=args.source,
        espn_series_id=args.espn_series_id,
        force=args.force,
    )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
