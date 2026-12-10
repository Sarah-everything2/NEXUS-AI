"""Chronological walk-forward evaluation for football predictions."""

import math

from integrations.football_intelligence.engine import predict_match
from integrations.football_intelligence.team_model import (
    estimate_expected_goals,
    validate_matches,
)


def backtest_matches(
    matches,
    *,
    min_train_matches=10,
    smoothing=5.0,
    max_goals=12,
):
    """
    Walk forward through chronologically ordered historical matches.

    Each fixture is predicted using strictly earlier matches. No random
    shuffling or future-result access is performed.
    """
    validated = validate_matches(matches, minimum=3)

    if isinstance(min_train_matches, bool) or not isinstance(min_train_matches, int):
        raise ValueError("min_train_matches must be an integer.")
    if not 3 <= min_train_matches < len(matches):
        raise ValueError("min_train_matches must be >= 3 and less than sample size.")

    predictions = []
    brier_total = 0.0
    log_loss_total = 0.0
    correct = 0
    labels = ("home", "draw", "away")

    for index in range(min_train_matches, len(matches)):
        actual = matches[index]
        home, away, hg, ag = validated[index]
        history = matches[:index]

        rates = estimate_expected_goals(
            history,
            home,
            away,
            smoothing=smoothing,
        )

        prediction = predict_match(
            home,
            away,
            rates["expected_home_goals"],
            rates["expected_away_goals"],
            max_goals=max_goals,
        )

        probs = prediction["probabilities"]
        vector = (
            probs["home_win"],
            probs["draw"],
            probs["away_win"],
        )

        outcome = "home" if hg > ag else "draw" if hg == ag else "away"
        actual_index = labels.index(outcome)

        brier = sum(
            (probability - (1.0 if i == actual_index else 0.0)) ** 2
            for i, probability in enumerate(vector)
        )

        log_loss = -math.log(max(vector[actual_index], 1e-15))
        predicted = labels[max(range(3), key=lambda i: vector[i])]

        brier_total += brier
        log_loss_total += log_loss
        correct += predicted == outcome

        predictions.append({
            "match_index": index,
            "home_team": home,
            "away_team": away,
            "actual_score": [hg, ag],
            "actual_outcome": outcome,
            "predicted_outcome": predicted,
            "probabilities": {
                "home": vector[0],
                "draw": vector[1],
                "away": vector[2],
            },
            "brier_score": brier,
            "log_loss": log_loss,
            "historical_matches_used": index,
        })

    count = len(predictions)

    return {
        "status": "WALK_FORWARD_BACKTEST_COMPLETE",
        "training_warmup_matches": min_train_matches,
        "evaluation_matches": count,
        "accuracy": correct / count,
        "mean_brier_score": brier_total / count,
        "mean_log_loss": log_loss_total / count,
        "predictions": predictions,
        "chronological": True,
        "future_data_used_for_prediction": False,
        "execution": False,
        "execution_authorized": False,
    }
