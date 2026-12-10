import pytest

from integrations.football_intelligence.engine import (
    evaluate_predictions,
    poisson_probability,
    predict_match,
)


def test_poisson_probabilities_are_valid():
    assert poisson_probability(0, 0) == 1.0
    assert poisson_probability(2, 0) == 0.0
    assert 0 < poisson_probability(1, 1.5) < 1


def test_match_prediction_returns_normalized_markets():
    result = predict_match("Home FC", "Away FC", 1.6, 1.1)
    probabilities = result["probabilities"]

    assert result["status"] == "ANALYSIS_ONLY"
    assert abs(
        probabilities["home_win"]
        + probabilities["draw"]
        + probabilities["away_win"] - 1
    ) < 1e-9
    assert 0 <= probabilities["btts_yes"] <= 1
    assert 0 <= probabilities["over_2_5"] <= 1
    assert len(result["top_correct_scores"]) == 5
    assert result["execution"] is False
    assert result["execution_authorized"] is False


def test_more_home_expected_goals_increases_home_win_probability():
    low = predict_match("A", "B", 0.8, 1.2)
    high = predict_match("A", "B", 2.4, 1.2)
    assert (
        high["probabilities"]["home_win"]
        > low["probabilities"]["home_win"]
    )


@pytest.mark.parametrize(
    "args",
    [
        ("", "B", 1, 1),
        ("A", "A", 1, 1),
        ("A", "B", -1, 1),
        ("A", "B", float("nan"), 1),
        ("A", "B", 1, float("inf")),
    ],
)
def test_invalid_match_inputs_are_rejected(args):
    with pytest.raises(ValueError):
        predict_match(*args)


def test_prediction_evaluation():
    result = evaluate_predictions([
        {
            "actual_outcome": "home",
            "probabilities": {
                "home": 0.7, "draw": 0.2, "away": 0.1
            },
        }
    ])
    assert result["sample_size"] == 1
    assert result["brier_score"] > 0
    assert result["log_loss"] > 0


def test_evaluation_rejects_invalid_probability_sum():
    with pytest.raises(ValueError):
        evaluate_predictions([
            {
                "actual_outcome": "draw",
                "probabilities": {
                    "home": 0.5, "draw": 0.5, "away": 0.5
                },
            }
        ])
