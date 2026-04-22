"""
Ball normalization — raw data from any source → standard schema.

This module is the single source of truth for the delivery schema.
All sources (CricAPI, ESPN, HTML fallback) must produce rows that
conform to this format before being passed to the store layer.
"""

import logging

logger = logging.getLogger("ipl26_scraper")

# ---------------------------------------------------------------------------
# Standard delivery schema
# ---------------------------------------------------------------------------

DELIVERY_SCHEMA = {
    "match_id": None,
    "match_title": None,
    "match_date": None,
    "status": None,
    "venue": None,
    "team_1": None,
    "team_2": None,
    "inning": None,
    "batting_team": None,
    "bowling_team": None,
    "over": None,
    "ball": None,
    "batsman": None,
    "bowler": None,
    "runs": 0,
    "extras": 0,
    "is_dot_ball": None,
    "is_wicket": 0,
    "description": None,
}

CSV_FIELDS = list(DELIVERY_SCHEMA.keys())


# ---------------------------------------------------------------------------
# CricAPI normalization (scorecard-level batter entry)
# ---------------------------------------------------------------------------


def normalize_delivery(raw):
    """
    Centralized schema mapping for a raw delivery/batter row from CricAPI.

    Input: a dict from the CricAPI scorecard batting array.
    Output: a dict with normalized field names.
    """
    return {
        "batsman": ((raw.get("batsman") or {}).get("name")) or "Unknown batter",
        "bowler": ((raw.get("bowler") or {}).get("name")) or None,
        "runs": int(raw.get("r", 0) or 0),
        "balls_faced": int(raw.get("b", 0) or 0),
        "is_wicket": 0 if raw.get("dismissal-text") == "not out" else 1,
        "dismissal_text": raw.get("dismissal-text"),
    }


# ---------------------------------------------------------------------------
# ESPN normalization (true ball-by-ball)
# ---------------------------------------------------------------------------


def normalize_espn_delivery(espn_row, match_metadata):
    """
    Convert an ESPN delivery dict (from fetch/espn.py) into the standard
    schema used by the store layer and frontend.

    ESPN deliveries already have over/ball/runs/extras, so this mainly
    enriches with match-level metadata.
    """
    teams = match_metadata.get("teams", [])
    return {
        "match_id": match_metadata.get("match_id"),
        "match_title": match_metadata.get("title"),
        "match_date": match_metadata.get("date"),
        "status": match_metadata.get("status"),
        "venue": match_metadata.get("venue"),
        "team_1": teams[0] if len(teams) > 0 else None,
        "team_2": teams[1] if len(teams) > 1 else None,
        "inning": espn_row.get("inning"),
        "batting_team": espn_row.get("batting_team"),
        "bowling_team": espn_row.get("bowling_team"),
        "over": espn_row.get("over"),
        "ball": espn_row.get("ball"),
        "batsman": espn_row.get("batsman", "Unknown"),
        "bowler": espn_row.get("bowler", "Unknown"),
        "runs": int(espn_row.get("runs", 0) or 0),
        "extras": int(espn_row.get("extras", 0) or 0),
        "is_dot_ball": espn_row.get("is_dot_ball"),
        "is_wicket": int(espn_row.get("is_wicket", 0) or 0),
        "description": espn_row.get("description", ""),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def infer_bowling_team(batting_team, teams):
    """Given the batting team and a 2-element teams list, return the other."""
    if batting_team and len(teams) == 2:
        return teams[1] if teams[0] == batting_team else teams[0]
    return None


# ---------------------------------------------------------------------------
# Integrity validators
# ---------------------------------------------------------------------------


def validate_match_ids(season_matches):
    """Ensure all match IDs in the season payload are unique."""
    ids = [m.get("match_id") for m in season_matches]
    duplicates = [mid for mid in set(ids) if ids.count(mid) > 1]
    if duplicates:
        logger.warning("Duplicate match IDs detected: %s", duplicates)
    return duplicates


def validate_overs_sanity(season_matches):
    """Check that no innings reports more than 20 overs (T20 sanity)."""
    issues = []
    for match in season_matches:
        for score in match.get("score_summary", []):
            overs = score.get("o")
            if overs is not None:
                overs_float = float(overs)
                if overs_float > 20.0:
                    issue = (
                        f"Match {match.get('match_id')}: "
                        f"{score.get('inning')} reports {overs} overs (>20)"
                    )
                    logger.warning(issue)
                    issues.append(issue)
    return issues


def validate_delivery_uniqueness(rows):
    """
    For true ball-by-ball data, ensure (match_id, innings, over, ball) is unique.
    For scorecard-level data (over=None), fall back to description-based dedup.
    """
    issues = []
    seen_balls = set()
    seen_descriptions = set()

    for row in rows:
        if row.get("over") is not None and row.get("ball") is not None:
            # True BnB data — key on ball identity
            key = (row["match_id"], row["inning"], row["over"], row["ball"])
            if key in seen_balls:
                issues.append(
                    f"Duplicate ball: match={row['match_id']} "
                    f"inn={row['inning']} over={row['over']}.{row['ball']}"
                )
                logger.warning(issues[-1])
            else:
                seen_balls.add(key)
        else:
            # Scorecard-level — key on description
            key = (
                row.get("match_id"),
                row.get("inning"),
                row.get("batsman"),
                row.get("bowler"),
                row.get("runs"),
                row.get("is_wicket"),
                row.get("description"),
            )
            if key in seen_descriptions:
                issues.append(
                    f"Duplicate scorecard entry: {row.get('batsman')} "
                    f"vs {row.get('bowler')} in match {row.get('match_id')}"
                )
                logger.warning(issues[-1])
            else:
                seen_descriptions.add(key)

    return issues


def validate_ball_sanity(rows):
    """
    Sanity check individual deliveries:
    - over <= 20 (T20)
    - ball <= 6
    - runs per ball <= 6 (excluding extras)
    """
    issues = []
    for row in rows:
        over = row.get("over")
        ball = row.get("ball")
        runs = row.get("runs", 0)

        if over is not None and int(over) > 20:
            issues.append(f"Over {over} exceeds T20 max in match {row.get('match_id')}")
        if ball is not None and int(ball) > 6:
            issues.append(f"Ball {ball} exceeds 6 in over {over}, match {row.get('match_id')}")
        if runs is not None and int(runs) > 6:
            # This can happen legitimately (overthrows), so just log debug
            logger.debug(
                "High runs off bat (%d) — possible overthrow: match=%s over=%s.%s",
                runs, row.get("match_id"), over, ball,
            )

    if issues:
        for issue in issues:
            logger.warning(issue)
    return issues
