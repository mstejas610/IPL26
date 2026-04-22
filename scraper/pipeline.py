"""
Pipeline orchestrator — multi-source fetch → normalize → store.

This is the core of the scraping pipeline. It coordinates the 4-layer
source strategy:

  Priority 1:   ESPN hidden JSON APIs (true ball-by-ball)
  Priority 1.5: Headless browser / Playwright (network intercept)
  Priority 2:   CricAPI (match discovery + scorecard fallback)
  Priority 3:   HTML scraping (future, placeholder)

The pipeline is designed to be idempotent: running it multiple times
overwrites outputs safely, and versioned snapshots preserve history.
"""

import logging
import time
from collections import defaultdict
from datetime import datetime, timezone

from scraper.fetch import cricapi, espn, fallback_html, browser
from scraper.analytics.engine import compute_all_analytics
from scraper.normalize.ball import (
    normalize_espn_delivery,
    validate_match_ids,
    validate_overs_sanity,
    validate_delivery_uniqueness,
    validate_ball_sanity,
)
from scraper.store.json_writer import (
    ensure_dirs,
    write_season_json,
    write_raw_cache,
    write_csv,
    save_snapshot,
    load_cached_match_ids,
    cache_match_ids,
    DATA_DIR,
)

logger = logging.getLogger("ipl26_scraper")

# ---------------------------------------------------------------------------
# Source enum
# ---------------------------------------------------------------------------

SOURCE_ESPN = "espn"
SOURCE_BROWSER = "browser"
SOURCE_CRICAPI = "cricapi"
SOURCE_HTML = "html"
SOURCE_AUTO = "auto"

# Circuit breaker: skip browser layer after this many consecutive failures
BROWSER_FAILURE_THRESHOLD = 3

# Incremental match cache directory
MATCHES_CACHE_DIR = DATA_DIR / "matches"


# ---------------------------------------------------------------------------
# Summarizers
# ---------------------------------------------------------------------------


def summarize_players(rows, player_key, stat_key):
    """Aggregate a stat by player and return the top 12."""
    totals = defaultdict(int)
    for row in rows:
        player = row.get(player_key)
        value = row.get(stat_key)
        if player and isinstance(value, int):
            totals[player] += value
    sorted_totals = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return [{"name": name, "value": value} for name, value in sorted_totals[:12]]


def summarize_teams(matches):
    """Build team standings from match metadata."""
    team_stats = defaultdict(
        lambda: {
            "matches": 0, "runs": 0, "wickets_lost": 0, "wins": 0,
            "dot_balls_faced": None, "dot_balls_bowled": None, "nature_points": None,
        }
    )
    for match in matches:
        for team in match.get("teams", []):
            if team:
                team_stats[team]["matches"] += 1
        if match.get("winner"):
            team_stats[match["winner"]]["wins"] += 1
        for score in match.get("score_summary", []):
            inning_label = score.get("inning", "")
            batting_team = next(
                (t for t in match.get("teams", []) if t.lower() in inning_label.lower()),
                None,
            )
            if batting_team:
                team_stats[batting_team]["runs"] += int(score.get("r", 0) or 0)
                team_stats[batting_team]["wickets_lost"] += int(score.get("w", 0) or 0)

    summaries = [{"name": name, **stats} for name, stats in team_stats.items()]
    return sorted(summaries, key=lambda item: (-item["wins"], -item["runs"], item["name"]))


def enrich_team_dot_balls(team_summaries, all_rows):
    """
    If we have true ball-by-ball data (is_dot_ball is not None),
    compute dot ball stats per team.
    """
    has_dot_data = any(row.get("is_dot_ball") is not None for row in all_rows)
    if not has_dot_data:
        return team_summaries

    dot_faced = defaultdict(int)
    dot_bowled = defaultdict(int)

    for row in all_rows:
        if row.get("is_dot_ball") == 1:
            bat_team = row.get("batting_team")
            bowl_team = row.get("bowling_team")
            if bat_team:
                dot_faced[bat_team] += 1
            if bowl_team:
                dot_bowled[bowl_team] += 1

    for team in team_summaries:
        name = team["name"]
        if name in dot_faced:
            team["dot_balls_faced"] = dot_faced[name]
        if name in dot_bowled:
            team["dot_balls_bowled"] = dot_bowled[name]
        if team["dot_balls_faced"] is not None and team["dot_balls_bowled"] is not None:
            team["nature_points"] = team["dot_balls_faced"] - team["dot_balls_bowled"]

    return team_summaries


# ---------------------------------------------------------------------------
# Payload builder
# ---------------------------------------------------------------------------


def build_season_payload(series_info, matches, rows, errors):
    """Assemble the final season.json payload."""
    season_complete = False
    end_date = series_info.get("endDate")
    if end_date:
        try:
            if len(end_date) == 10:
                parsed_end = datetime.fromisoformat(end_date).date()
                season_complete = datetime.now(timezone.utc).date() > parsed_end
        except ValueError:
            pass

    # Compute dot-ball leaderboard if data is available
    has_dot_data = any(row.get("is_dot_ball") is not None for row in rows)
    top_dot_ball_batters = []
    if has_dot_data:
        top_dot_ball_batters = summarize_players(rows, "batsman", "is_dot_ball")

    team_summaries = summarize_teams(matches)
    team_summaries = enrich_team_dot_balls(team_summaries, rows)

    # Count actual ball-by-ball rows (where over is not None)
    true_bnb_count = sum(1 for r in rows if r.get("over") is not None)

    # Compute advanced analytics from BnB data
    analytics = compute_all_analytics(rows)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "provider": "Multi-source (ESPN + Browser + CricAPI)",
            "note": f"{true_bnb_count} true BnB deliveries, {len(rows) - true_bnb_count} scorecard-level entries",
        },
        "season_complete": season_complete,
        "summary": {
            "matches_discovered": len(matches),
            "matches_with_data": len(matches),
            "balls": true_bnb_count,
            "runs": sum(int(r.get("runs", 0) or 0) for r in rows),
            "wickets": sum(int(r.get("is_wicket", 0) or 0) for r in rows),
            "dot_balls": sum(1 for r in rows if r.get("is_dot_ball") == 1) if has_dot_data else None,
            "top_batters": summarize_players(rows, "batsman", "runs"),
            "top_bowlers": summarize_players(rows, "bowler", "is_wicket"),
            "top_dot_ball_batters": top_dot_ball_batters,
            "teams": team_summaries,
        },
        "analytics": analytics,
        "matches": matches,
        "balls": rows,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Per-match fetch with fallback
# ---------------------------------------------------------------------------


def fetch_match_data(
    cricapi_session, espn_session, api_key, match_id, metadata,
    source=SOURCE_AUTO, espn_match_id=None, espn_series_id=None,
    browser_session=None, browser_failures=0,
):
    """
    Fetch data for a single match using the 4-layer fallback strategy.

    Returns (rows, source_used, raw_data, browser_failures).
    """
    rows = []
    source_used = None
    raw_data = None

    # --- Layer 1: ESPN ball-by-ball ---
    if source in (SOURCE_AUTO, SOURCE_ESPN) and espn_session:
        mid = espn_match_id or match_id
        try:
            espn_deliveries = espn.fetch_ball_by_ball(
                espn_session, mid, series_id=espn_series_id
            )
            if espn_deliveries:
                rows = [
                    normalize_espn_delivery(d, metadata) for d in espn_deliveries
                ]
                source_used = SOURCE_ESPN
                logger.info(
                    "Match %s: got %d BnB deliveries from ESPN",
                    match_id, len(rows),
                )
                return rows, source_used, None, browser_failures
            else:
                logger.debug("Match %s: ESPN returned 0 deliveries, trying fallback", match_id)
        except Exception as exc:
            logger.warning("Match %s: ESPN failed (%s), trying browser fallback", match_id, exc)

    # --- Layer 1.5: Headless browser (network intercept) ---
    browser_ok = (
        source in (SOURCE_AUTO, SOURCE_BROWSER)
        and browser.is_available()
        and browser_failures < BROWSER_FAILURE_THRESHOLD
    )
    if browser_ok:
        match_url = f"https://www.espncricinfo.com/match/{espn_match_id or match_id}/full-scorecard"
        try:
            if browser_session and browser_session.active:
                browser_deliveries = browser_session.fetch(match_url, match_id=match_id)
            else:
                browser_deliveries = browser.fetch_via_browser(match_url, match_id=match_id)

            if browser_deliveries:
                rows = [
                    normalize_espn_delivery(d, metadata) for d in browser_deliveries
                ]
                source_used = SOURCE_BROWSER
                browser_failures = 0  # reset on success
                logger.info(
                    "Match %s: got %d BnB deliveries via browser intercept",
                    match_id, len(rows),
                )
                return rows, source_used, None, browser_failures
            else:
                browser_failures += 1
                logger.debug(
                    "Match %s: browser returned 0 deliveries (failures: %d/%d), trying CricAPI",
                    match_id, browser_failures, BROWSER_FAILURE_THRESHOLD,
                )
        except Exception as exc:
            browser_failures += 1
            logger.warning(
                "Match %s: browser failed (%s) (failures: %d/%d), falling back to CricAPI",
                match_id, exc, browser_failures, BROWSER_FAILURE_THRESHOLD,
            )
    elif browser_failures >= BROWSER_FAILURE_THRESHOLD:
        logger.debug("Match %s: browser circuit breaker open, skipping", match_id)

    # --- Layer 2: CricAPI scorecard ---
    if source in (SOURCE_AUTO, SOURCE_CRICAPI) and cricapi_session:
        try:
            raw_data = cricapi.fetch_match_scorecard(cricapi_session, api_key, match_id)
            rows = cricapi.parse_scorecard_rows(raw_data, metadata)
            source_used = SOURCE_CRICAPI
            logger.info(
                "Match %s: got %d scorecard entries from CricAPI",
                match_id, len(rows),
            )
            return rows, source_used, raw_data, browser_failures
        except Exception as exc:
            logger.warning("Match %s: CricAPI failed (%s), trying HTML fallback", match_id, exc)

    # --- Layer 3: HTML scraping (placeholder) ---
    if source in (SOURCE_AUTO, SOURCE_HTML):
        rows = fallback_html.fetch_balls_from_html(
            f"https://www.espncricinfo.com/match/{match_id}"
        )
        if rows:
            source_used = SOURCE_HTML
            return rows, source_used, None, browser_failures

    # All sources failed
    logger.error("Match %s: all data sources failed", match_id)
    return [], None, None, browser_failures


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def run_pipeline(
    api_key,
    dry_run=False,
    single_match_id=None,
    source=SOURCE_AUTO,
    espn_series_id=None,
    request_delay=1,
    force=False,
):
    """
    Execute the full scraping pipeline.

    Args:
        api_key: CricAPI key
        dry_run: if True, fetch + validate but don't write
        single_match_id: if set, only scrape this match
        source: force a specific source ("auto", "espn", "browser", "cricapi", "html")
        espn_series_id: ESPN series ID if known
        request_delay: seconds between API calls
        force: if True, bypass incremental cache and re-fetch all matches

    Returns:
        exit code (0 = success, 1 = failure)
    """
    run_start = time.monotonic()
    ensure_dirs()
    MATCHES_CACHE_DIR.mkdir(exist_ok=True)

    # Build sessions
    cricapi_session = cricapi.build_session()
    espn_session = espn.build_session() if source in (SOURCE_AUTO, SOURCE_ESPN) else None

    # Browser session (reused across matches)
    use_browser = source in (SOURCE_AUTO, SOURCE_BROWSER) and browser.is_available()
    browser_session = None
    if use_browser:
        logger.info("Playwright available — launching reusable browser session")
    elif source == SOURCE_BROWSER and not browser.is_available():
        logger.warning("--source browser requested but Playwright is not installed")

    generation_errors = []

    # ---- Step 1: Discover matches (CricAPI primary for discovery) ----
    try:
        series_id, series_info = cricapi.fetch_series_id(cricapi_session, api_key)
        basic_matches = cricapi.fetch_series_matches(cricapi_session, api_key, series_id)
    except Exception as exc:
        logger.error("Failed to load season feed: %s", exc)
        if not dry_run:
            cached = load_cached_match_ids()
            payload = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "season_complete": False,
                "summary": {
                    "matches_discovered": len(cached),
                    "matches_with_data": 0,
                    "balls": 0, "runs": 0, "wickets": 0, "dot_balls": None,
                    "top_batters": [], "top_bowlers": [], "top_dot_ball_batters": [],
                    "teams": [],
                },
                "matches": cached,
                "balls": [],
                "errors": [f"Failed to load season feed: {exc}"],
            }
            write_season_json(payload)
            write_csv([])
        return 1

    # Filter to single match if requested
    if single_match_id:
        basic_matches = [m for m in basic_matches if m.get("id") == single_match_id]
        if not basic_matches:
            logger.error("Match %s not found in season feed", single_match_id)
            return 1

    # ---- Step 2 + 3: Fetch + normalize per match ----
    all_rows = []
    season_matches = []
    cached_matches = []
    source_stats = defaultdict(int)
    matches_failed = 0
    matches_cached = 0
    browser_failures = 0

    # Open browser session context if needed
    browser_ctx = browser.BrowserSession() if use_browser else None

    try:
        if browser_ctx:
            browser_ctx.__enter__()

        for basic_match in basic_matches:
            match_id = basic_match.get("id")
            logger.info("Processing match %s …", match_id)

            # --- Incremental cache: skip if already processed ---
            match_cache_path = MATCHES_CACHE_DIR / f"{match_id}.json"
            if match_cache_path.exists() and not force and not single_match_id:
                try:
                    import json
                    cached_data = json.loads(match_cache_path.read_text(encoding="utf-8"))
                    cached_rows = cached_data.get("rows", [])
                    cached_meta = cached_data.get("metadata", {})
                    if cached_rows:
                        all_rows.extend(cached_rows)
                        season_matches.append(cached_meta)
                        cached_matches.append({"id": match_id, "title": cached_meta.get("title", "")})
                        source_stats[cached_data.get("source", "cached")] += 1
                        matches_cached += 1
                        logger.info("Match %s: loaded from cache (%d rows)", match_id, len(cached_rows))
                        continue
                except Exception as exc:
                    logger.warning("Match %s: cache read failed (%s), re-fetching", match_id, exc)

            # Get metadata from the basic match info first
            try:
                raw_data = cricapi.fetch_match_scorecard(cricapi_session, api_key, match_id)
            except Exception as exc:
                logger.warning("Could not fetch CricAPI scorecard for metadata: %s", exc)
                raw_data = basic_match

            metadata = cricapi.build_match_metadata(raw_data)

            # Fetch delivery data using multi-source fallback
            rows, source_used, raw_cache_data, browser_failures = fetch_match_data(
                cricapi_session=cricapi_session,
                espn_session=espn_session,
                api_key=api_key,
                match_id=match_id,
                metadata=metadata,
                source=source,
                espn_series_id=espn_series_id,
                browser_session=browser_ctx,
                browser_failures=browser_failures,
            )

            if rows:
                source_stats[source_used] += 1
            else:
                matches_failed += 1
                generation_errors.append(f"Match {match_id}: no data from any source")
                continue

            # Cache raw data
            if not dry_run and raw_cache_data:
                write_raw_cache(match_id, raw_cache_data)

            match_summary = {
                **metadata,
                "balls": sum(1 for r in rows if r.get("over") is not None),
                "total_runs": sum(int(s.get("r", 0) or 0) for s in metadata.get("score_summary", []) or []),
                "total_wickets": sum(int(s.get("w", 0) or 0) for s in metadata.get("score_summary", []) or []),
                "_source": source_used,
            }
            season_matches.append(match_summary)
            all_rows.extend(rows)
            cached_matches.append({"id": match_id, "title": metadata["title"]})

            # Save per-match cache for incremental runs
            if not dry_run:
                import json as _json
                match_cache_path.write_text(
                    _json.dumps({
                        "source": source_used,
                        "metadata": match_summary,
                        "rows": rows,
                    }, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

            time.sleep(request_delay)

    finally:
        if browser_ctx:
            browser_ctx.__exit__(None, None, None)

    # ---- Step 4: Validate ----
    dup_ids = validate_match_ids(season_matches)
    if dup_ids:
        generation_errors.append(f"Duplicate match IDs: {dup_ids}")

    overs_issues = validate_overs_sanity(season_matches)
    generation_errors.extend(overs_issues)

    delivery_issues = validate_delivery_uniqueness(all_rows)
    if delivery_issues:
        generation_errors.append(
            f"{len(delivery_issues)} duplicate delivery/scorecard entries detected"
        )

    ball_issues = validate_ball_sanity(all_rows)
    if ball_issues:
        generation_errors.append(f"{len(ball_issues)} ball sanity issues detected")

    # Note if any matches used scorecard fallback
    if source_stats.get(SOURCE_CRICAPI, 0) > 0:
        generation_errors.append(
            f"{source_stats[SOURCE_CRICAPI]} matches used CricAPI scorecard (not true BnB). "
            "Dot-ball and delivery-level analytics are unavailable for these matches."
        )

    # ---- Step 5: Write outputs ----
    if not dry_run:
        cache_match_ids(cached_matches)
        write_csv(all_rows)
        payload = build_season_payload(series_info, season_matches, all_rows, generation_errors)
        write_season_json(payload)
        save_snapshot(payload)
    else:
        payload = build_season_payload(series_info, season_matches, all_rows, generation_errors)
        logger.info(
            "DRY RUN: %d matches, %d rows validated, %d issues",
            len(season_matches), len(all_rows), len(generation_errors),
        )

    # ---- Report ----
    elapsed = time.monotonic() - run_start
    logger.info("=" * 50)
    logger.info("Pipeline complete in %.1fs", elapsed)
    logger.info("  Matches: %d processed, %d failed", len(season_matches), matches_failed)
    logger.info("  Rows: %d total", len(all_rows))
    for src, count in sorted(source_stats.items()):
        logger.info("  Source %s: %d matches", src, count)
    logger.info("  Issues: %d", len(generation_errors))
    logger.info("=" * 50)

    return 0
