import pytest

from integrations.football_intelligence.team_model import (
    calculate_elo_ratings,
    estimate_expected_goals,
    team_form,
)


MATCHES = [
    {"home_team": "A", "away_team": "B", "home_goals": 2, "away_goals": 0},
    {"home_team": "C", "away_team": "A", "home_goals": 1, "away_goals": 1},
    {"home_team": "B", "away_team": "C", "home_goals": 3, "away_goals": 1},
    {"home_team": "A", "away_team": "C", "home_goals": 3, "away_goals": 1},
    {"home_team": "B", "away_team": "A", "home_goals": 0, "away_goals": 2},
    {"home_team": "C", "away_team": "B", "home_goals": 2, "away_goals": 2},
]


def test_team_form_uses_latest_matches():
    result = team_form(MATCHES, "A", window=2)
    assert result["matches"] == 2
    assert result["wins"] == 2
    assert result["recent_results"] == ["W", "W"]


def test_elo_ratings_update_after_results():
    result = calculate_elo_ratings(MATCHES)
    assert result["matches_processed"] == len(MATCHES)
    assert result["ratings"]["A"] > 1500
    assert len(result["history"]) == len(MATCHES)


def test_elo_is_zero_sum_for_each_update():
    result = calculate_elo_ratings(MATCHES)
    for item in result["history"]:
        change_home = item["home_rating_after"] - item["home_rating_before"]
        change_away = item["away_rating_after"] - item["away_rating_before"]
        assert abs(change_home + change_away) < 1e-9


def test_expected_goals_are_positive_and_finite():
    result = estimate_expected_goals(MATCHES, "A", "B")
    assert result["expected_home_goals"] > 0
    assert result["expected_away_goals"] > 0
    assert result["execution"] is False


def test_invalid_team_form_window_rejected():
    with pytest.raises(ValueError):
        team_form(MATCHES, "A", window=0)


def test_invalid_historical_score_rejected():
    bad = [dict(MATCHES[0], home_goals=-1)]
    with pytest.raises(ValueError):
        team_form(bad, "A")


def test_same_team_rejected():
    with pytest.raises(ValueError):
        estimate_expected_goals(MATCHES, "A", "A")
