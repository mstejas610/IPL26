"""
HTML scraping fallback — last resort when APIs are unavailable.

This module is a PLACEHOLDER for future implementation. It would use
BeautifulSoup or lxml to extract ball-by-ball data from rendered HTML
pages (ESPNcricinfo, Cricbuzz, etc.).

Priority 3 source — only used when:
  1. CricAPI has no BnB data (bbbEnabled=false)
  2. ESPN JSON endpoints are blocked or rate-limited
"""

import logging

logger = logging.getLogger("ipl26_scraper")


def fetch_balls_from_html(match_url):
    """
    Placeholder: scrape ball-by-ball data from an HTML match page.

    Future implementation would:
    1. Fetch the match page HTML
    2. Parse the commentary section using BeautifulSoup
    3. Extract delivery data from structured HTML elements
    4. Return normalized delivery dicts

    Returns an empty list for now.
    """
    logger.info(
        "HTML fallback scraper not yet implemented. "
        "Would attempt to scrape: %s", match_url
    )
    return []


def is_available():
    """Check if HTML scraping dependencies are installed."""
    try:
        import bs4  # noqa: F401
        return True
    except ImportError:
        return False
