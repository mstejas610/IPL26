"""
Headless browser fallback — network-intercept via Playwright.

Instead of parsing HTML, this module launches a headless Chromium browser,
navigates to the ESPN match page, and intercepts the JSON API responses
the frontend itself fetches. This gives us the same clean structured data
as the ESPN API module, but works even when direct API access is blocked.

Used as:
  - Layer 1.5: between ESPN direct API and CricAPI scorecard fallback
  - Only activated when Playwright is installed
  - Graceful skip when not available (is_available() returns False)

Install:
  pip install playwright && playwright install chromium
"""

import json
import logging
import re
from typing import Optional

logger = logging.getLogger("ipl26_scraper")

# ---------------------------------------------------------------------------
# Availability check
# ---------------------------------------------------------------------------

_PLAYWRIGHT_AVAILABLE: Optional[bool] = None


def is_available():
    """Check if Playwright + Chromium are installed and usable."""
    global _PLAYWRIGHT_AVAILABLE
    if _PLAYWRIGHT_AVAILABLE is not None:
        return _PLAYWRIGHT_AVAILABLE
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        _PLAYWRIGHT_AVAILABLE = True
    except ImportError:
        _PLAYWRIGHT_AVAILABLE = False
    return _PLAYWRIGHT_AVAILABLE


# ---------------------------------------------------------------------------
# URL patterns to intercept (ESPN API domain only)
# ---------------------------------------------------------------------------

# Tight filter: only capture ESPN's consumer API commentary responses
INTERCEPT_DOMAIN = "hs-consumer-api.espncricinfo.com"
INTERCEPT_PATHS = re.compile(r"/(comments|commentary|plays)", re.IGNORECASE)


def _should_capture(url: str) -> bool:
    """Check if a response URL matches ESPN's API commentary endpoints."""
    return INTERCEPT_DOMAIN in url and bool(INTERCEPT_PATHS.search(url))


# ---------------------------------------------------------------------------
# BrowserSession — reusable Chromium instance
# ---------------------------------------------------------------------------


class BrowserSession:
    """
    Manages a single Chromium instance across multiple match fetches.

    Usage:
        with BrowserSession() as bs:
            data1 = bs.fetch(url1, "match_1")
            data2 = bs.fetch(url2, "match_2")
    """

    def __init__(self):
        self._playwright = None
        self._browser = None

    def __enter__(self):
        if not is_available():
            return self
        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-extensions",
            ],
        )
        logger.info("BrowserSession: Chromium launched (reusable instance)")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._browser:
            try:
                self._browser.close()
            except Exception:
                pass
        if self._playwright:
            try:
                self._playwright.stop()
            except Exception:
                pass
        self._browser = None
        self._playwright = None

    @property
    def active(self):
        return self._browser is not None

    def fetch(self, match_url: str, match_id: str = "", timeout_ms: int = 30000) -> list:
        """
        Open a match page and intercept API responses.

        Returns list of delivery dicts, or empty list on failure.
        """
        if not self.active:
            logger.debug("BrowserSession not active — skipping")
            return []

        captured_responses = []

        try:
            context = self._browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
                viewport={"width": 1280, "height": 720},
            )
            page = context.new_page()

            def handle_response(response):
                url = response.url
                if not _should_capture(url):
                    return
                try:
                    if response.status == 200:
                        content_type = response.headers.get("content-type", "")
                        if "json" in content_type:
                            body = response.json()
                            captured_responses.append({
                                "url": url,
                                "data": body,
                            })
                            logger.debug(
                                "Browser intercepted: %s (%d bytes)",
                                url[:120], len(json.dumps(body)),
                            )
                except Exception as exc:
                    logger.debug("Failed to capture response from %s: %s", url[:80], exc)

            page.on("response", handle_response)
            page.goto(match_url, wait_until="networkidle", timeout=timeout_ms)

            # Scroll to trigger lazy-loaded commentary
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2000)

            context.close()

        except Exception as exc:
            logger.warning("Browser fetch failed for %s: %s", match_url, exc)
            return []

        # Parse all captured responses
        all_deliveries = []
        for captured in captured_responses:
            data = captured["data"]
            if isinstance(data, dict) and "comments" in data:
                deliveries = _parse_intercepted_comments(data, match_id)
                all_deliveries.extend(deliveries)
                logger.info(
                    "Browser: parsed %d deliveries from %s",
                    len(deliveries), captured["url"][:80],
                )

        # Deduplicate by (inning, over, ball)
        seen = set()
        unique = []
        for d in all_deliveries:
            key = (d["inning"], d["over"], d["ball"])
            if key not in seen:
                seen.add(key)
                unique.append(d)

        logger.info(
            "Browser fetch complete: %d unique deliveries from %d responses",
            len(unique), len(captured_responses),
        )
        return unique


# ---------------------------------------------------------------------------
# Legacy function — wraps BrowserSession for single-match use
# ---------------------------------------------------------------------------


def fetch_via_browser(match_url: str, match_id: str = "", timeout_ms: int = 30000) -> list:
    """
    Launch headless Chromium for a single match fetch.
    Prefer BrowserSession.fetch() in the pipeline for multi-match runs.
    """
    if not is_available():
        return []
    with BrowserSession() as bs:
        return bs.fetch(match_url, match_id, timeout_ms)


# ---------------------------------------------------------------------------
# Commentary parser (shared by BrowserSession and legacy function)
# ---------------------------------------------------------------------------


def _parse_intercepted_comments(json_data: dict, match_id: str) -> list:
    """
    Parse an intercepted ESPN comments/commentary JSON response into
    delivery dicts compatible with the ESPN normalizer.
    """
    deliveries = []
    comments = json_data.get("comments", [])

    for comment in comments:
        if not comment.get("oversActual") and comment.get("oversActual") != 0:
            continue

        over_actual = comment.get("oversActual", 0)
        over_number = comment.get("overNumber", int(over_actual) if over_actual else 0)
        ball_number = comment.get("ballNumber", 0)

        batter_info = comment.get("batsmanStriker") or {}
        batsman = (
            batter_info.get("longName")
            or batter_info.get("name")
            or batter_info.get("cardLong")
            or "Unknown"
        )

        bowler_info = comment.get("bowlerStriker") or {}
        bowler = (
            bowler_info.get("longName")
            or bowler_info.get("name")
            or bowler_info.get("cardLong")
            or "Unknown"
        )

        batsman_runs = int(comment.get("batsmanRuns", 0) or 0)
        total_runs = int(comment.get("totalRuns", 0) or 0)
        extras = total_runs - batsman_runs
        is_wicket = bool(comment.get("isWicket", False))
        is_dot = total_runs == 0 and extras == 0
        inning_num = comment.get("inningNumber", 1)

        text_items = comment.get("commentTextItems") or []
        description = ""
        if text_items:
            parts = []
            for item in text_items:
                if isinstance(item, dict):
                    parts.append(item.get("html") or item.get("text") or "")
                elif isinstance(item, str):
                    parts.append(item)
            description = " ".join(parts).strip()
        if not description:
            description = comment.get("title", f"{over_number}.{ball_number}")

        batting_team = None
        bowling_team = None
        bat_team_info = comment.get("batsmanTeam") or comment.get("battingTeam") or {}
        bowl_team_info = comment.get("bowlerTeam") or comment.get("bowlingTeam") or {}
        if isinstance(bat_team_info, dict):
            batting_team = bat_team_info.get("longName") or bat_team_info.get("name")
        if isinstance(bowl_team_info, dict):
            bowling_team = bowl_team_info.get("longName") or bowl_team_info.get("name")

        deliveries.append({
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
            "_source": "browser",
        })

    return deliveries
