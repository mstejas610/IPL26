"""
CricAPI / CricketData source — match discovery + scorecard fallback.

This is the existing source. It provides structured match metadata and
scorecard-level batting entries, but NOT true ball-by-ball data
(bbbEnabled=false on most keys).

Used as:
  - Priority 1 for match discovery (series search, match list)
  - Priority 3 fallback for scorecard data when ESPN is unavailable
"""

import logging
import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger("ipl26_scraper")

# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------

SERIES_SEARCH_URL = "https://api.cricapi.com/v1/series"
CURRENT_MATCHES_URL = "https://api.cricapi.com/v1/currentMatches"
MATCH_SCORECARD_URL = "https://api.cricapi.com/v1/match_scorecard"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
}

TARGET_SERIES_NAME = "Indian Premier League 2026"
TIMEOUT_SECONDS = 20
REQUEST_DELAY = 1


# ---------------------------------------------------------------------------
# Session builder
# ---------------------------------------------------------------------------


def build_session():
    """Create an HTTP session with retry + backoff for CricAPI."""
    session = requests.Session()
    session.headers.update(HEADERS)

    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _api_get(session, url, **params):
    """Execute a CricAPI GET request and validate the response."""
    response = session.get(url, params=params, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise ValueError(f"CricAPI call failed for {url}: {payload}")
    return payload


# ---------------------------------------------------------------------------
# Match discovery
# ---------------------------------------------------------------------------


def fetch_series_id(session, api_key):
    """Find the IPL 2026 series by name and return (series_id, series_info)."""
    payload = _api_get(
        session, SERIES_SEARCH_URL,
        apikey=api_key, offset=0, search="Indian Premier League",
    )
    for series in payload.get("data", []):
        if series.get("name") == TARGET_SERIES_NAME:
            logger.info("CricAPI series found: %s (id=%s)", series["name"], series["id"])
            return series["id"], series
    raise RuntimeError(f"Could not find series {TARGET_SERIES_NAME!r} in CricAPI.")


def fetch_series_matches(session, api_key, series_id):
    """Return a date-sorted list of matches in the given series."""
    payload = _api_get(session, CURRENT_MATCHES_URL, apikey=api_key, offset=0)
    matches = [m for m in payload.get("data", []) if m.get("series_id") == series_id]
    matches.sort(key=lambda m: m.get("dateTimeGMT") or m.get("date") or "")
    logger.info("CricAPI returned %d matches for series %s", len(matches), series_id)
    return matches


# ---------------------------------------------------------------------------
# Scorecard fetch (fallback — no true ball-by-ball)
# ---------------------------------------------------------------------------


def fetch_match_scorecard(session, api_key, match_id):
    """Fetch the scorecard for a single match. Returns the 'data' dict."""
    payload = _api_get(
        session, MATCH_SCORECARD_URL,
        apikey=api_key, offset=0, id=match_id,
    )
    return payload.get("data", {})


# ---------------------------------------------------------------------------
# Metadata builder
# ---------------------------------------------------------------------------


def build_match_metadata(match_data):
    """Extract normalized metadata from a CricAPI match response."""
    team_images = {}
    for team in match_data.get("teamInfo", []) or []:
        if team.get("name") and team.get("img"):
            team_images[team["name"]] = team["img"]

    return {
        "match_id": match_data.get("id"),
        "title": match_data.get("name"),
        "short_name": match_data.get("name"),
        "date": match_data.get("dateTimeGMT") or match_data.get("date"),
        "status": match_data.get("status"),
        "venue": match_data.get("venue"),
        "teams": match_data.get("teams", []),
        "winner": match_data.get("matchWinner"),
        "team_images": team_images,
        "bbb_enabled": bool(match_data.get("bbbEnabled")),
        "score_summary": match_data.get("score", []),
    }


# ---------------------------------------------------------------------------
# Scorecard → flat rows (fallback when no BnB source is available)
# ---------------------------------------------------------------------------


def parse_scorecard_rows(match_data, metadata):
    """
    Convert CricAPI scorecard batting entries into flat rows.
    These are batter-level summaries, NOT true ball-by-ball.
    """
    from scraper.normalize.ball import normalize_delivery, infer_bowling_team

    rows = []
    teams = metadata["teams"]

    for inning_index, inning in enumerate(match_data.get("scorecard", []) or [], start=1):
        inning_name = inning.get("inning", f"Inning {inning_index}")
        batting_team = next(
            (team for team in teams if team.lower() in inning_name.lower()), None
        )
        bowling_team = infer_bowling_team(batting_team, teams)

        for batter in inning.get("batting", []) or []:
            delivery = normalize_delivery(batter)
            description = (
                f"{inning_name}: {delivery['batsman']} scored "
                f"{delivery['runs']} off {delivery['balls_faced']}"
            )
            if delivery["dismissal_text"]:
                description += f" ({delivery['dismissal_text']})"

            rows.append({
                "match_id": metadata["match_id"],
                "match_title": metadata["title"],
                "match_date": metadata["date"],
                "status": metadata["status"],
                "venue": metadata["venue"],
                "team_1": teams[0] if len(teams) > 0 else None,
                "team_2": teams[1] if len(teams) > 1 else None,
                "inning": inning_index,
                "batting_team": batting_team,
                "bowling_team": bowling_team,
                "over": None,
                "ball": None,
                "batsman": delivery["batsman"],
                "bowler": delivery["bowler"],
                "runs": delivery["runs"],
                "extras": 0,
                "is_dot_ball": None,
                "is_wicket": delivery["is_wicket"],
                "description": description,
            })

    return rows
