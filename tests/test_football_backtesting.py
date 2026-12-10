import pytest

from integrations.football_intelligence.backtesting import backtest_matches


MATCHES = []
for i in range(24):
    if i % 3 == 0:
        score = (2, 0)
    elif i % 3 == 1:
        score = (1, 1)
    else:
        score = (0, 2)

    MATCHES.append({
        "home_team": "A" if i % 2 == 0 else "B",
        "away_team": "B" if i % 2 == 0 else "A",
        "home_goals": score[0],
        "away_goals": score[1],
    })


def test_walk_forward_backtest_runs():
    result = backtest_matches(MATCHES, min_train_matches=10)

    assert result["status"] == "WALK_FORWARD_BACKTEST_COMPLETE"
    assert result["evaluation_matches"] == 14
    assert result["chronological"] is True
    assert result["future_data_used_for_prediction"] is False
    assert result["execution_authorized"] is False


def test_each_prediction_uses_only_prior_matches():
    result = backtest_matches(MATCHES, min_train_matches=10)

    for item in result["predictions"]:
        assert item["historical_matches_used"] == item["match_index"]


def test_invalid_warmup_rejected():
    with pytest.raises(ValueError):
        backtest_matches(MATCHES, min_train_matches=24)


def test_invalid_match_data_rejected():
    with pytest.raises(ValueError):
        backtest_matches([{"home_team": "A"}] * 4)
