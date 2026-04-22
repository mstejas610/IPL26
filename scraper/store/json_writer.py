"""
Store layer — write JSON and CSV outputs.

All output writing is centralized here so the pipeline orchestrator
doesn't need to know about file paths or formats.
"""

import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from scraper.normalize.ball import CSV_FIELDS

logger = logging.getLogger("ipl26_scraper")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
OUTPUT_CSV = ROOT_DIR / "ipl_2026_ball_by_ball.csv"
SEASON_JSON = DATA_DIR / "season.json"
MATCH_IDS_CACHE = DATA_DIR / "match_ids.json"


def ensure_dirs():
    """Create all required output directories."""
    DATA_DIR.mkdir(exist_ok=True)
    RAW_DIR.mkdir(exist_ok=True)
    SNAPSHOT_DIR.mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


def write_json(path, payload):
    """Write a dict to a JSON file with pretty formatting."""
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def write_season_json(payload):
    """Write the main season.json file."""
    write_json(SEASON_JSON, payload)
    logger.info("Wrote season.json (%d matches)", len(payload.get("matches", [])))


def write_raw_cache(match_id, match_data):
    """Cache a raw API response for a single match."""
    write_json(RAW_DIR / f"{match_id}.json", match_data)


def save_snapshot(payload):
    """Save a versioned snapshot for reproducibility."""
    date_stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    snapshot_path = SNAPSHOT_DIR / f"{date_stamp}.json"
    write_json(snapshot_path, payload)
    logger.info("Snapshot saved: %s", snapshot_path.name)


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def write_csv(rows):
    """Write the ball-by-ball CSV export."""
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        if rows:
            # Only write fields that are in CSV_FIELDS (strip internal keys like _source)
            clean_rows = [{k: row.get(k) for k in CSV_FIELDS} for row in rows]
            writer.writerows(clean_rows)
    logger.info("Wrote CSV with %d rows", len(rows))


# ---------------------------------------------------------------------------
# Match ID cache
# ---------------------------------------------------------------------------


def load_cached_match_ids():
    """Load previously cached match IDs."""
    if not MATCH_IDS_CACHE.exists():
        return []
    try:
        payload = json.loads(MATCH_IDS_CACHE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return payload.get("matches", [])


def cache_match_ids(matches):
    """Save the current match ID list for next run."""
    write_json(
        MATCH_IDS_CACHE,
        {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "matches": matches,
        },
    )
