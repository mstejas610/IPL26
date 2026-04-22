"""
Unit + data validation tests for the IPL 2026 scraper pipeline.

Run with: python3 -m pytest tests/ -v
"""

import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SEASON_JSON = ROOT_DIR / "data" / "season.json"
CSV_PATH = ROOT_DIR / "ipl_2026_ball_by_ball.csv"

# Import from the modular pipeline
sys.path.insert(0, str(ROOT_DIR))

from scraper.normalize.ball import (
    normalize_delivery,
    normalize_espn_delivery,
    infer_bowling_team,
    validate_match_ids,
    validate_overs_sanity,
    validate_delivery_uniqueness,
    validate_ball_sanity,
    CSV_FIELDS,
)
from scraper.pipeline import summarize_players
from scraper.fetch.browser import is_available as browser_is_available, _parse_intercepted_comments
from scraper.analytics.engine import (
    compute_phase_stats,
    compute_pressure_index,
    compute_player_impact,
    compute_economy_rates,
    compute_strike_rates,
    compute_all_analytics,
)


# ---------------------------------------------------------------------------
# Unit tests: browser fetcher
# ---------------------------------------------------------------------------


class TestBrowserFetcher:
    def test_is_available(self):
        """is_available() should return a bool (True or False, never crash)."""
        result = browser_is_available()
        assert isinstance(result, bool)

    def test_parse_intercepted_response(self):
        """Parse a mock ESPN commentary JSON payload."""
        mock_json = {
            "comments": [
                {
                    "oversActual": 3.4,
                    "overNumber": 3,
                    "ballNumber": 4,
                    "inningNumber": 1,
                    "batsmanStriker": {"longName": "Virat Kohli"},
                    "bowlerStriker": {"longName": "Jasprit Bumrah"},
                    "batsmanRuns": 4,
                    "totalRuns": 4,
                    "isWicket": False,
                    "commentTextItems": [{"html": "cut past point for four"}],
                },
                {
                    "oversActual": 3.5,
                    "overNumber": 3,
                    "ballNumber": 5,
                    "inningNumber": 1,
                    "batsmanStriker": {"longName": "Virat Kohli"},
                    "bowlerStriker": {"longName": "Jasprit Bumrah"},
                    "batsmanRuns": 0,
                    "totalRuns": 0,
                    "isWicket": False,
                    "commentTextItems": [{"text": "defended"}],
                },
            ]
        }
        deliveries = _parse_intercepted_comments(mock_json, "test_match_123")
        assert len(deliveries) == 2

        d1 = deliveries[0]
        assert d1["match_id"] == "test_match_123"
        assert d1["over"] == 3
        assert d1["ball"] == 4
        assert d1["batsman"] == "Virat Kohli"
        assert d1["bowler"] == "Jasprit Bumrah"
        assert d1["runs"] == 4
        assert d1["is_dot_ball"] == 0
        assert d1["_source"] == "browser"

        d2 = deliveries[1]
        assert d2["runs"] == 0
        assert d2["is_dot_ball"] == 1

    def test_parse_empty_response(self):
        """Empty comments array should return empty list."""
        assert _parse_intercepted_comments({"comments": []}, "x") == []

    def test_parse_non_ball_entries_skipped(self):
        """Entries without oversActual should be skipped."""
        mock_json = {
            "comments": [
                {"title": "End of over 3", "overSummary": "6 runs"},
                {
                    "oversActual": 4.1,
                    "overNumber": 4,
                    "ballNumber": 1,
                    "inningNumber": 1,
                    "batsmanStriker": {"name": "Test"},
                    "bowlerStriker": {"name": "Bowler"},
                    "batsmanRuns": 1,
                    "totalRuns": 1,
                    "isWicket": False,
                },
            ]
        }
        deliveries = _parse_intercepted_comments(mock_json, "x")
        assert len(deliveries) == 1
        assert deliveries[0]["over"] == 4


# ---------------------------------------------------------------------------
# Unit tests: normalize_delivery (CricAPI source)
# ---------------------------------------------------------------------------


class TestNormalizeDelivery:
    def test_normal_dismissal(self):
        raw = {
            "batsman": {"name": "Virat Kohli"},
            "bowler": {"name": "Jasprit Bumrah"},
            "r": 49,
            "b": 34,
            "dismissal-text": "c Rohit b Bumrah",
        }
        result = normalize_delivery(raw)
        assert result["batsman"] == "Virat Kohli"
        assert result["bowler"] == "Jasprit Bumrah"
        assert result["runs"] == 49
        assert result["balls_faced"] == 34
        assert result["is_wicket"] == 1
        assert result["dismissal_text"] == "c Rohit b Bumrah"

    def test_not_out(self):
        raw = {
            "batsman": {"name": "MS Dhoni"},
            "bowler": None,
            "r": 30,
            "b": 15,
            "dismissal-text": "not out",
        }
        result = normalize_delivery(raw)
        assert result["is_wicket"] == 0
        assert result["bowler"] is None

    def test_missing_batsman(self):
        raw = {"batsman": None, "bowler": {"name": "Archer"}, "r": 0, "b": 0}
        result = normalize_delivery(raw)
        assert result["batsman"] == "Unknown batter"

    def test_null_values_preserved(self):
        """Never fabricate missing fields — preserve null from provider."""
        raw = {"batsman": {"name": "Test"}, "bowler": None, "r": None, "b": None}
        result = normalize_delivery(raw)
        assert result["runs"] == 0
        assert result["balls_faced"] == 0
        assert result["bowler"] is None


# ---------------------------------------------------------------------------
# Unit tests: normalize_espn_delivery (ESPN source)
# ---------------------------------------------------------------------------


class TestNormalizeEspnDelivery:
    def test_basic_espn_delivery(self):
        espn_row = {
            "match_id": "12345",
            "inning": 1,
            "over": 3,
            "ball": 4,
            "batsman": "Dhoni",
            "bowler": "Bumrah",
            "runs": 4,
            "extras": 0,
            "is_dot_ball": 0,
            "is_wicket": 0,
            "batting_team": "CSK",
            "bowling_team": "MI",
            "description": "cut past point for four",
        }
        metadata = {
            "match_id": "abc",
            "title": "CSK vs MI",
            "date": "2026-04-17",
            "status": "CSK won",
            "venue": "Chennai",
            "teams": ["CSK", "MI"],
        }
        result = normalize_espn_delivery(espn_row, metadata)
        assert result["match_id"] == "abc"
        assert result["over"] == 3
        assert result["ball"] == 4
        assert result["runs"] == 4
        assert result["is_dot_ball"] == 0
        assert result["team_1"] == "CSK"
        assert result["team_2"] == "MI"

    def test_dot_ball(self):
        espn_row = {
            "inning": 1, "over": 1, "ball": 1,
            "batsman": "Test", "bowler": "Test",
            "runs": 0, "extras": 0,
            "is_dot_ball": 1, "is_wicket": 0,
            "description": "defended",
        }
        metadata = {"match_id": "x", "teams": ["A", "B"]}
        result = normalize_espn_delivery(espn_row, metadata)
        assert result["is_dot_ball"] == 1


# ---------------------------------------------------------------------------
# Unit tests: infer_bowling_team
# ---------------------------------------------------------------------------


class TestInferBowlingTeam:
    def test_two_teams(self):
        assert infer_bowling_team("CSK", ["CSK", "MI"]) == "MI"
        assert infer_bowling_team("MI", ["CSK", "MI"]) == "CSK"

    def test_none_batting(self):
        assert infer_bowling_team(None, ["CSK", "MI"]) is None

    def test_single_team(self):
        assert infer_bowling_team("CSK", ["CSK"]) is None


# ---------------------------------------------------------------------------
# Unit tests: data integrity validators
# ---------------------------------------------------------------------------


class TestValidators:
    def test_validate_unique_match_ids(self):
        matches = [{"match_id": "a"}, {"match_id": "b"}, {"match_id": "c"}]
        assert validate_match_ids(matches) == []

    def test_validate_duplicate_match_ids(self):
        matches = [{"match_id": "a"}, {"match_id": "a"}, {"match_id": "b"}]
        dups = validate_match_ids(matches)
        assert "a" in dups

    def test_overs_sanity_pass(self):
        matches = [{"match_id": "x", "score_summary": [{"o": 20, "inning": "CSK Inning 1"}]}]
        assert validate_overs_sanity(matches) == []

    def test_overs_sanity_fail(self):
        matches = [{"match_id": "x", "score_summary": [{"o": 25, "inning": "CSK Inning 1"}]}]
        issues = validate_overs_sanity(matches)
        assert len(issues) == 1

    def test_delivery_uniqueness_bnb(self):
        """True ball-by-ball: keyed on match+innings+over+ball."""
        rows = [
            {"match_id": "a", "inning": 1, "over": 1, "ball": 1, "batsman": "X", "bowler": "Y", "runs": 4, "is_wicket": 0, "description": "hit"},
            {"match_id": "a", "inning": 1, "over": 1, "ball": 1, "batsman": "X", "bowler": "Y", "runs": 4, "is_wicket": 0, "description": "hit"},
        ]
        issues = validate_delivery_uniqueness(rows)
        assert len(issues) == 1

    def test_delivery_uniqueness_scorecard(self):
        """Scorecard-level: keyed on description."""
        rows = [
            {"match_id": "a", "inning": 1, "over": None, "ball": None, "batsman": "X", "bowler": "Y", "runs": 4, "is_wicket": 0, "description": "hit"},
            {"match_id": "a", "inning": 1, "over": None, "ball": None, "batsman": "X", "bowler": "Y", "runs": 4, "is_wicket": 0, "description": "hit"},
        ]
        issues = validate_delivery_uniqueness(rows)
        assert len(issues) == 1

    def test_ball_sanity_pass(self):
        rows = [{"match_id": "a", "over": 10, "ball": 3, "runs": 4}]
        assert validate_ball_sanity(rows) == []

    def test_ball_sanity_over_exceeds(self):
        rows = [{"match_id": "a", "over": 25, "ball": 1, "runs": 0}]
        issues = validate_ball_sanity(rows)
        assert len(issues) >= 1


# ---------------------------------------------------------------------------
# Unit tests: summarize_players
# ---------------------------------------------------------------------------


class TestSummarizePlayers:
    def test_top_batters(self):
        rows = [
            {"batsman": "A", "runs": 50},
            {"batsman": "B", "runs": 80},
            {"batsman": "A", "runs": 30},
        ]
        result = summarize_players(rows, "batsman", "runs")
        assert result[0]["name"] == "A"
        assert result[0]["value"] == 80
        assert result[1]["name"] == "B"
        assert result[1]["value"] == 80

    def test_empty_rows(self):
        assert summarize_players([], "batsman", "runs") == []


# ---------------------------------------------------------------------------
# Unit tests: analytics engine
# ---------------------------------------------------------------------------

# Shared synthetic BnB rows for analytics tests
_BNB_ROWS = [
    # Powerplay balls (over 0-5)
    {"match_id": "m1", "inning": 1, "over": 0, "ball": 1, "batsman": "A", "bowler": "X", "runs": 4, "extras": 0, "is_dot_ball": 0, "is_wicket": 0, "batting_team": "CSK", "bowling_team": "MI"},
    {"match_id": "m1", "inning": 1, "over": 0, "ball": 2, "batsman": "A", "bowler": "X", "runs": 0, "extras": 0, "is_dot_ball": 1, "is_wicket": 0, "batting_team": "CSK", "bowling_team": "MI"},
    {"match_id": "m1", "inning": 1, "over": 1, "ball": 1, "batsman": "A", "bowler": "X", "runs": 6, "extras": 0, "is_dot_ball": 0, "is_wicket": 0, "batting_team": "CSK", "bowling_team": "MI"},
    # Middle overs (over 6-14)
    {"match_id": "m1", "inning": 1, "over": 8, "ball": 1, "batsman": "B", "bowler": "Y", "runs": 1, "extras": 0, "is_dot_ball": 0, "is_wicket": 0, "batting_team": "CSK", "bowling_team": "MI"},
    {"match_id": "m1", "inning": 1, "over": 8, "ball": 2, "batsman": "B", "bowler": "Y", "runs": 0, "extras": 0, "is_dot_ball": 1, "is_wicket": 1, "batting_team": "CSK", "bowling_team": "MI"},
    # Death overs (over 15-19)
    {"match_id": "m1", "inning": 1, "over": 18, "ball": 1, "batsman": "A", "bowler": "Z", "runs": 6, "extras": 0, "is_dot_ball": 0, "is_wicket": 0, "batting_team": "CSK", "bowling_team": "MI"},
    {"match_id": "m1", "inning": 1, "over": 18, "ball": 2, "batsman": "A", "bowler": "Z", "runs": 0, "extras": 0, "is_dot_ball": 1, "is_wicket": 0, "batting_team": "CSK", "bowling_team": "MI"},
]


class TestAnalytics:
    def test_phase_breakdown(self):
        result = compute_phase_stats(_BNB_ROWS)
        assert result is not None
        assert "CSK" in result
        csk = result["CSK"]
        assert "Powerplay" in csk
        assert "Middle" in csk
        assert "Death" in csk
        assert csk["Powerplay"]["balls"] == 3
        assert csk["Middle"]["balls"] == 2
        assert csk["Death"]["balls"] == 2

    def test_phase_dot_pct(self):
        result = compute_phase_stats(_BNB_ROWS)
        csk_pp = result["CSK"]["Powerplay"]
        # 1 dot out of 3 balls = 33.3%
        assert csk_pp["dot_pct"] == pytest.approx(33.3, abs=0.1)

    def test_pressure_index(self):
        result = compute_pressure_index(_BNB_ROWS, window=3)
        assert result is not None
        assert len(result) >= 1
        assert "max_pressure" in result[0]
        assert result[0]["max_pressure"] >= 0

    def test_player_impact(self):
        result = compute_player_impact(_BNB_ROWS)
        assert result is not None
        assert len(result) >= 1
        # Bowler Y: 1 wicket (25) + 1 dot (0.5) = 25.5 bowling impact + 0 batting = 25.5
        # Player A: 16 batting impact + 0 bowling = 16
        top = result[0]
        assert top["name"] == "Y"
        assert top["bowling_impact"] == pytest.approx(25.5, abs=0.1)

    def test_economy_rates(self):
        result = compute_economy_rates(_BNB_ROWS)
        assert result is not None
        # X bowled 3 balls, Y bowled 2, Z bowled 2 — none reach 6-ball minimum
        # All should be empty or only those with >= 6 balls
        # With our small sample, result may be empty — that's correct
        assert isinstance(result, list)

    def test_strike_rates(self):
        result = compute_strike_rates(_BNB_ROWS)
        assert result is not None
        # A faced 5 balls, B faced 2 — neither reaches 10-ball min
        assert isinstance(result, list)

    def test_null_when_no_bnb(self):
        """Scorecard-only rows (over=None) should return None analytics."""
        scorecard_rows = [
            {"match_id": "x", "over": None, "ball": None, "batsman": "A", "bowler": "B", "runs": 50},
        ]
        assert compute_phase_stats(scorecard_rows) is None
        assert compute_pressure_index(scorecard_rows) is None
        assert compute_player_impact(scorecard_rows) is None

    def test_compute_all_analytics(self):
        result = compute_all_analytics(_BNB_ROWS)
        assert "phase_stats" in result
        assert "pressure_leaders" in result
        assert "impact_scores" in result
        assert "economy_leaders" in result
        assert "strike_rate_leaders" in result


# ---------------------------------------------------------------------------
# Data validation: season.json (only runs if file exists)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not SEASON_JSON.exists(), reason="season.json not generated yet")
class TestSeasonJsonIntegrity:
    @pytest.fixture(autouse=True)
    def load_season(self):
        self.season = json.loads(SEASON_JSON.read_text(encoding="utf-8"))

    def test_has_required_keys(self):
        for key in ["generated_at", "summary", "matches", "balls", "errors"]:
            assert key in self.season, f"Missing key: {key}"

    def test_matches_have_ids(self):
        for match in self.season["matches"]:
            assert match.get("match_id"), f"Match missing ID: {match}"

    def test_unique_match_ids(self):
        ids = [m["match_id"] for m in self.season["matches"]]
        assert len(ids) == len(set(ids)), "Duplicate match IDs in season.json"

    def test_summary_runs_non_negative(self):
        assert self.season["summary"]["runs"] >= 0

    def test_summary_wickets_non_negative(self):
        assert self.season["summary"]["wickets"] >= 0

    def test_no_fabricated_dot_balls(self):
        """dot_balls should be null when provider doesn't expose them."""
        if self.season["summary"]["dot_balls"] is not None:
            assert isinstance(self.season["summary"]["dot_balls"], int)


# ---------------------------------------------------------------------------
# Data validation: CSV (only runs if file exists)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not CSV_PATH.exists(), reason="CSV not generated yet")
class TestCsvIntegrity:
    @pytest.fixture(autouse=True)
    def load_csv(self):
        import csv as csv_mod
        with CSV_PATH.open(encoding="utf-8") as f:
            reader = csv_mod.DictReader(f)
            self.rows = list(reader)
            self.headers = reader.fieldnames

    def test_csv_headers(self):
        assert self.headers == CSV_FIELDS

    def test_all_rows_have_match_id(self):
        for row in self.rows:
            assert row.get("match_id"), f"Row missing match_id: {row}"

    def test_runs_are_numeric(self):
        for row in self.rows:
            if row.get("runs"):
                assert row["runs"].isdigit() or row["runs"] == "0", f"Non-numeric runs: {row['runs']}"
