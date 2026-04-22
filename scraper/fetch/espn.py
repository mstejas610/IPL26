"""
ESPNcricinfo source — true ball-by-ball data via hidden JSON APIs.

This is the primary source for delivery-level data. ESPN's consumer API
exposes ball-by-ball commentary as structured JSON, even though the website
renders it as HTML.

Endpoint patterns:
  - Series search:  /v1/pages/series/home?seriesId={id}
  - Match schedule: /v1/pages/series/schedule?seriesId={id}
  - Match details:  /v1/pages/match/details?seriesId={id}&matchId={id}
  - Ball-by-ball:   /v1/pages/match/comments?seriesId={id}&matchId={id}&...

Used as:
  - Priority 1 for ball-by-ball data (true delivery-level)
  - Priority 2 for match discovery (if CricAPI is down)
"""

import logging
import time
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger("ipl26_scraper")

# ---------------------------------------------------------------------------
# API base & endpoints
# ---------------------------------------------------------------------------

ESPN_API_BASE = "https://hs-consumer-api.espncricinfo.com/v1/pages"
ESPN_SITE_API = "https://site.web.api.espn.com/apis/v2/sports/cricket"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.espncricinfo.com",
    "Referer": "https://www.espncricinfo.com/",
}

TIMEOUT_SECONDS = 25
REQUEST_DELAY = 1.5  # slightly more conservative for ESPN


# ---------------------------------------------------------------------------
# Session builder
# ---------------------------------------------------------------------------


def build_session():
    """Create an HTTP session with retry + backoff for ESPN."""
    session = requests.Session()
    session.headers.update(HEADERS)

    retry = Retry(
        total=3,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    return session


def _espn_get(session, url, **params):
    """Execute an ESPN API GET request."""
    params.setdefault("lang", "en")
    response = session.get(url, params=params, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


# ---------------------------------------------------------------------------
# Series discovery
# ---------------------------------------------------------------------------


def search_series(session, search_term="Indian Premier League 2026"):
    """
    Search for an IPL series on ESPN and return (series_id, series_info) or None.

    ESPN doesn't have a direct series search API, so we use the site search
    and filter for cricket series results.
    """
    search_url = "https://search.espncricinfo.com/ci/content/site/search.html"
    try:
        # Try the hs-consumer-api series listing
        url = f"{ESPN_API_BASE}/series/home"
        # ESPN requires a known seriesId — we'll need to discover it
        # For IPL, the pattern is usually predictable
        # IPL 2024 was seriesId=1410320, IPL 2025 was around 1422602
        # We try common patterns or fall back to search
        logger.debug("ESPN series search not directly available, using match-level discovery")
        return None
    except Exception as exc:
        logger.debug("ESPN series search failed: %s", exc)
        return None


def fetch_series_schedule(session, series_id):
    """Fetch the match schedule for a known ESPN series ID."""
    url = f"{ESPN_API_BASE}/series/schedule"
    try:
        data = _espn_get(session, url, seriesId=series_id)
        matches = []
        for match_group in data.get("content", {}).get("matches", []):
            if isinstance(match_group, dict):
                matches.append(match_group)
            elif isinstance(match_group, list):
                matches.extend(match_group)
        logger.info("ESPN returned %d matches for series %s", len(matches), series_id)
        return matches
    except Exception as exc:
        logger.warning("ESPN schedule fetch failed for series %s: %s", series_id, exc)
        return []


# ---------------------------------------------------------------------------
# Match details
# ---------------------------------------------------------------------------


def fetch_match_details(session, match_id, series_id=None):
    """Fetch full match details from ESPN."""
    url = f"{ESPN_API_BASE}/match/details"
    params = {"matchId": match_id}
    if series_id:
        params["seriesId"] = series_id
    try:
        data = _espn_get(session, url, **params)
        return data
    except requests.HTTPError as exc:
        logger.warning("ESPN match details failed for %s: %s", match_id, exc)
        return None
    except Exception as exc:
        logger.warning("ESPN match details error for %s: %s", match_id, exc)
        return None


# ---------------------------------------------------------------------------
# Ball-by-ball commentary (the main prize)
# ---------------------------------------------------------------------------


def fetch_ball_by_ball(session, match_id, series_id=None, innings=None):
    """
    Fetch ball-by-ball commentary from ESPN's comments endpoint.

    Returns a list of normalized delivery dicts in our standard schema, or
    an empty list if the endpoint is unavailable.

    Each page of the comments API returns ~100 deliveries. We paginate
    through all pages for each innings.
    """
    all_deliveries = []
    innings_to_fetch = innings if innings else [1, 2, 3, 4]  # up to 4 for super overs

    for inning_num in innings_to_fetch:
        page = 1
        has_more = True

        while has_more:
            try:
                deliveries, has_more = _fetch_comments_page(
                    session, match_id, series_id, inning_num, page
                )
                if not deliveries:
                    break
                all_deliveries.extend(deliveries)
                page += 1
                time.sleep(0.5)  # gentle rate limit between pages
            except requests.HTTPError as exc:
                if exc.response and exc.response.status_code == 404:
                    # No more innings
                    break
                logger.warning(
                    "ESPN BnB page %d innings %d failed for match %s: %s",
                    page, inning_num, match_id, exc,
                )
                break
            except Exception as exc:
                logger.warning(
                    "ESPN BnB error (match=%s, inn=%d, page=%d): %s",
                    match_id, inning_num, page, exc,
                )
                break

    logger.info(
        "ESPN returned %d deliveries for match %s",
        len(all_deliveries), match_id,
    )
    return all_deliveries


def _fetch_comments_page(session, match_id, series_id, inning_num, page):
    """
    Fetch a single page of ball-by-ball commentary from ESPN.

    Returns (deliveries_list, has_more_pages).
    """
    url = f"{ESPN_API_BASE}/match/comments"
    params = {
        "matchId": match_id,
        "inningNumber": inning_num,
        "commentType": "ALL",
        "sortDirection": "ASC",
        "fromInningOver": -1,
        "page": page,
    }
    if series_id:
        params["seriesId"] = series_id

    data = _espn_get(session, url, **params)

    comments = data.get("comments", [])
    if not comments:
        return [], False

    deliveries = []
    for comment in comments:
        delivery = _parse_espn_comment(comment, match_id, inning_num)
        if delivery:
            deliveries.append(delivery)

    # Check pagination
    pagination = data.get("pagination", {})
    has_more = bool(pagination.get("nextPage"))

    return deliveries, has_more


def _parse_espn_comment(comment, match_id, inning_num):
    """
    Parse a single ESPN commentary entry into our standard delivery format.

    ESPN comment structure (key fields):
    {
        "oversActual": 15.3,
        "overNumber": 15,
        "ballNumber": 3,
        "batsmanStriker": {"longName": "...", "id": ...},
        "bowlerStriker": {"longName": "...", "id": ...},
        "totalRuns": 4,
        "batsmanRuns": 4,
        "wpiRuns": 0,
        "isWicket": false,
        "isFour": true,
        "isSix": false,
        "title": "15.3",
        "commentTextItems": [{"html": "..."}],
        ...
    }
    """
    # Skip non-ball entries (like end-of-over summaries)
    if not comment.get("oversActual") and comment.get("oversActual") != 0:
        return None

    over_actual = comment.get("oversActual", 0)
    over_number = comment.get("overNumber", int(over_actual))
    ball_number = comment.get("ballNumber", 0)

    # Batter info
    batter_info = comment.get("batsmanStriker") or {}
    batsman = (
        batter_info.get("longName")
        or batter_info.get("name")
        or batter_info.get("cardLong")
        or "Unknown"
    )

    # Bowler info
    bowler_info = comment.get("bowlerStriker") or {}
    bowler = (
        bowler_info.get("longName")
        or bowler_info.get("name")
        or bowler_info.get("cardLong")
        or "Unknown"
    )

    # Runs
    batsman_runs = int(comment.get("batsmanRuns", 0) or 0)
    total_runs = int(comment.get("totalRuns", 0) or 0)
    extras = total_runs - batsman_runs

    # Wicket
    is_wicket = bool(comment.get("isWicket", False))

    # Dot ball: 0 total runs and no extras
    is_dot = total_runs == 0 and extras == 0

    # Commentary text
    text_items = comment.get("commentTextItems") or []
    description = ""
    if text_items:
        # commentTextItems is a list of dicts with "html" or "text" keys
        parts = []
        for item in text_items:
            if isinstance(item, dict):
                parts.append(item.get("html") or item.get("text") or "")
            elif isinstance(item, str):
                parts.append(item)
        description = " ".join(parts).strip()
    if not description:
        description = comment.get("title", f"{over_number}.{ball_number}")

    # Team info (may be in batsmanTeam / bowlerTeam)
    batting_team = None
    bowling_team = None
    bat_team_info = comment.get("batsmanTeam") or comment.get("battingTeam") or {}
    bowl_team_info = comment.get("bowlerTeam") or comment.get("bowlingTeam") or {}
    if isinstance(bat_team_info, dict):
        batting_team = bat_team_info.get("longName") or bat_team_info.get("name")
    if isinstance(bowl_team_info, dict):
        bowling_team = bowl_team_info.get("longName") or bowl_team_info.get("name")

    return {
        "match_id": match_id,
        "inning": inning_num,
        "over": over_number,
        "ball": ball_number,
        "batsman": batsman,
        "bowler": bowler,
        "runs": batsman_runs,
        "extras": extras,
        "is_dot_ball": 1 if is_dot else 0,
        "is_wicket": 1 if is_wicket else 0,
        "batting_team": batting_team,
        "bowling_team": bowling_team,
        "description": description,
        "_source": "espn",
    }


# ---------------------------------------------------------------------------
# ESPN match ID discovery via CricAPI match mapping
# ---------------------------------------------------------------------------


def find_espn_match_id(session, team1, team2, match_date):
    """
    Attempt to find an ESPN match ID by searching their site.
    This is a best-effort discovery method.

    Returns the ESPN numeric match ID or None.
    """
    try:
        search_query = f"{team1} vs {team2} IPL 2026"
        search_url = "https://search.espncricinfo.com/ci/content/site/search.html"
        resp = session.get(
            search_url,
            params={"search": search_query, "type": "event"},
            timeout=TIMEOUT_SECONDS,
        )
        # This returns HTML — we'd need to parse it for match links
        # For now, return None and let the fallback handle it
        logger.debug("ESPN match ID discovery is experimental — returning None")
        return None
    except Exception as exc:
        logger.debug("ESPN match ID search failed: %s", exc)
        return None
