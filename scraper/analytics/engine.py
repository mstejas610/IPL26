"""
Analytics engine — compute advanced stats from ball-by-ball data.

Takes normalized delivery rows and produces:
  - Phase breakdown (Powerplay / Middle / Death)
  - Pressure index (rolling dot-ball density)
  - Player impact scores (composite batting + bowling + dot-ball metric)
  - Economy rates per bowler
  - Strike rates per batter

All functions return None when insufficient BnB data is available,
matching the pipeline's null-safe pattern.
"""

import logging
from collections import defaultdict

logger = logging.getLogger("ipl26_scraper")


# ---------------------------------------------------------------------------
# Phase definitions (T20)
# ---------------------------------------------------------------------------

PHASE_POWERPLAY = {"name": "Powerplay", "start": 0, "end": 5}   # overs 1-6 (0-indexed: 0-5)
PHASE_MIDDLE = {"name": "Middle", "start": 6, "end": 14}         # overs 7-15
PHASE_DEATH = {"name": "Death", "start": 15, "end": 19}          # overs 16-20

PHASES = [PHASE_POWERPLAY, PHASE_MIDDLE, PHASE_DEATH]


def _has_bnb_data(rows):
    """Check if rows contain true ball-by-ball data (not just scorecard)."""
    return any(r.get("over") is not None for r in rows) if rows else False


def _get_phase(over):
    """Return the phase name for a given 0-indexed over number."""
    if over is None:
        return None
    for phase in PHASES:
        if phase["start"] <= over <= phase["end"]:
            return phase["name"]
    return None


# ---------------------------------------------------------------------------
# Phase breakdown
# ---------------------------------------------------------------------------


def compute_phase_stats(rows):
    """
    Breakdown by phase: runs, wickets, balls, dot balls, dot%.

    Returns a dict keyed by team name, each containing per-phase stats,
    or None if no BnB data is available.
    """
    if not _has_bnb_data(rows):
        return None

    # Structure: team -> phase -> {runs, wickets, balls, dots}
    stats = defaultdict(lambda: {
        p["name"]: {"runs": 0, "wickets": 0, "balls": 0, "dots": 0}
        for p in PHASES
    })

    for row in rows:
        over = row.get("over")
        if over is None:
            continue

        phase = _get_phase(over)
        if not phase:
            continue

        batting_team = row.get("batting_team")
        if not batting_team:
            continue

        bucket = stats[batting_team][phase]
        bucket["balls"] += 1
        bucket["runs"] += int(row.get("runs", 0) or 0)
        bucket["runs"] += int(row.get("extras", 0) or 0)
        bucket["wickets"] += int(row.get("is_wicket", 0) or 0)
        if row.get("is_dot_ball") == 1:
            bucket["dots"] += 1

    # Compute dot% and format
    result = {}
    for team, phases_data in stats.items():
        team_phases = {}
        for phase_name, data in phases_data.items():
            balls = data["balls"]
            team_phases[phase_name] = {
                "runs": data["runs"],
                "wickets": data["wickets"],
                "balls": balls,
                "dots": data["dots"],
                "dot_pct": round(data["dots"] / balls * 100, 1) if balls > 0 else 0.0,
            }
        result[team] = team_phases

    return result


# ---------------------------------------------------------------------------
# Pressure index
# ---------------------------------------------------------------------------


def compute_pressure_index(rows, window=6):
    """
    Rolling dot-ball density over last N balls per match.

    Returns a list of {match_id, over, ball, pressure} entries
    for the most recent state per match, or None if no BnB data.
    """
    if not _has_bnb_data(rows):
        return None

    # Group by match
    match_rows = defaultdict(list)
    for row in rows:
        if row.get("over") is not None:
            match_rows[row["match_id"]].append(row)

    pressure_leaders = []
    for match_id, m_rows in match_rows.items():
        sorted_rows = sorted(m_rows, key=lambda r: (r.get("inning", 1), r.get("over", 0), r.get("ball", 0)))

        # Track rolling window
        recent_dots = []
        max_pressure = 0.0
        max_pressure_bowler = None

        for row in sorted_rows:
            is_dot = 1 if row.get("is_dot_ball") == 1 else 0
            recent_dots.append(is_dot)
            if len(recent_dots) > window:
                recent_dots.pop(0)

            if len(recent_dots) == window:
                pressure = sum(recent_dots) / window
                if pressure > max_pressure:
                    max_pressure = pressure
                    max_pressure_bowler = row.get("bowler")

        if max_pressure_bowler:
            pressure_leaders.append({
                "match_id": match_id,
                "bowler": max_pressure_bowler,
                "max_pressure": round(max_pressure, 3),
            })

    # Return top pressure overs across all matches
    return sorted(pressure_leaders, key=lambda x: -x["max_pressure"])


# ---------------------------------------------------------------------------
# Player impact scoring
# ---------------------------------------------------------------------------


def compute_player_impact(rows):
    """
    Composite impact score per player.

    Formula:
      Batting impact = runs scored
      Bowling impact = (wickets × 25) + (dot_balls_bowled × 0.5)
      Total impact = batting + bowling

    Returns top 12 impact players or None.
    """
    if not _has_bnb_data(rows):
        return None

    batting_impact = defaultdict(float)
    bowling_impact = defaultdict(float)

    for row in rows:
        if row.get("over") is None:
            continue

        batsman = row.get("batsman")
        bowler = row.get("bowler")
        runs = int(row.get("runs", 0) or 0)
        is_wicket = int(row.get("is_wicket", 0) or 0)
        is_dot = 1 if row.get("is_dot_ball") == 1 else 0

        if batsman:
            batting_impact[batsman] += runs
        if bowler:
            bowling_impact[bowler] += (is_wicket * 25) + (is_dot * 0.5)

    # Merge
    all_players = set(batting_impact.keys()) | set(bowling_impact.keys())
    impact_scores = []
    for player in all_players:
        bat = batting_impact.get(player, 0)
        bowl = bowling_impact.get(player, 0)
        impact_scores.append({
            "name": player,
            "batting_impact": round(bat, 1),
            "bowling_impact": round(bowl, 1),
            "total_impact": round(bat + bowl, 1),
        })

    impact_scores.sort(key=lambda x: -x["total_impact"])
    return impact_scores[:12]


# ---------------------------------------------------------------------------
# Economy rate
# ---------------------------------------------------------------------------


def compute_economy_rates(rows):
    """
    Bowler economy rate = runs conceded / overs bowled.

    Returns top 12 most economical bowlers (min 6 balls) or None.
    """
    if not _has_bnb_data(rows):
        return None

    bowler_stats = defaultdict(lambda: {"balls": 0, "runs": 0})

    for row in rows:
        if row.get("over") is None:
            continue
        bowler = row.get("bowler")
        if not bowler:
            continue

        bowler_stats[bowler]["balls"] += 1
        bowler_stats[bowler]["runs"] += int(row.get("runs", 0) or 0) + int(row.get("extras", 0) or 0)

    result = []
    for bowler, stats in bowler_stats.items():
        if stats["balls"] >= 6:  # minimum 1 over
            overs = stats["balls"] / 6
            economy = stats["runs"] / overs
            result.append({
                "name": bowler,
                "economy": round(economy, 2),
                "overs": round(overs, 1),
                "runs_conceded": stats["runs"],
            })

    result.sort(key=lambda x: x["economy"])
    return result[:12]


# ---------------------------------------------------------------------------
# Strike rate
# ---------------------------------------------------------------------------


def compute_strike_rates(rows):
    """
    Batter strike rate = (runs / balls_faced) × 100.

    Returns top 12 highest SR batters (min 10 balls) or None.
    """
    if not _has_bnb_data(rows):
        return None

    batter_stats = defaultdict(lambda: {"balls": 0, "runs": 0})

    for row in rows:
        if row.get("over") is None:
            continue
        batsman = row.get("batsman")
        if not batsman:
            continue

        batter_stats[batsman]["balls"] += 1
        batter_stats[batsman]["runs"] += int(row.get("runs", 0) or 0)

    result = []
    for batsman, stats in batter_stats.items():
        if stats["balls"] >= 10:  # minimum threshold
            sr = (stats["runs"] / stats["balls"]) * 100
            result.append({
                "name": batsman,
                "strike_rate": round(sr, 1),
                "runs": stats["runs"],
                "balls_faced": stats["balls"],
            })

    result.sort(key=lambda x: -x["strike_rate"])
    return result[:12]


# ---------------------------------------------------------------------------
# Aggregate entry point
# ---------------------------------------------------------------------------


def compute_all_analytics(rows):
    """
    Compute all analytics and return as a single dict.
    Each field is None when BnB data is unavailable.
    """
    return {
        "phase_stats": compute_phase_stats(rows),
        "pressure_leaders": compute_pressure_index(rows),
        "impact_scores": compute_player_impact(rows),
        "economy_leaders": compute_economy_rates(rows),
        "strike_rate_leaders": compute_strike_rates(rows),
    }
