"""Statistical football match modelling. Analysis only; never places bets."""

import math


def _number(value, name, minimum=0.0):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric.")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be numeric.") from None
    if not math.isfinite(result) or result < minimum:
        raise ValueError(f"{name} must be finite and >= {minimum}.")
    return result


def poisson_probability(goals, expected_goals):
    """Return P(X=goals) for a Poisson-distributed goal count."""
    if isinstance(goals, bool) or not isinstance(goals, int) or goals < 0:
        raise ValueError("goals must be a non-negative integer.")

    rate = _number(expected_goals, "expected_goals")
    if rate == 0:
        return 1.0 if goals == 0 else 0.0

    return math.exp(
        goals * math.log(rate) - rate - math.lgamma(goals + 1)
    )


def predict_match(
    home_team,
    away_team,
    home_expected_goals,
    away_expected_goals,
    *,
    max_goals=12,
):
    """
    Build a truncated Poisson score matrix and normalized market probabilities.

    Expected goals must come from an independently validated model or data
    source. This function does not invent team form or xG values.
    """
    if not isinstance(home_team, str) or not home_team.strip():
        raise ValueError("home_team is required.")
    if not isinstance(away_team, str) or not away_team.strip():
        raise ValueError("away_team is required.")
    if home_team.strip().casefold() == away_team.strip().casefold():
        raise ValueError("A team cannot play itself.")
    if isinstance(max_goals, bool) or not isinstance(max_goals, int):
        raise ValueError("max_goals must be an integer.")
    if not 3 <= max_goals <= 20:
        raise ValueError("max_goals must be between 3 and 20.")

    home_rate = _number(home_expected_goals, "home_expected_goals")
    away_rate = _number(away_expected_goals, "away_expected_goals")

    home = [poisson_probability(i, home_rate) for i in range(max_goals + 1)]
    away = [poisson_probability(i, away_rate) for i in range(max_goals + 1)]

    raw = [[h * a for a in away] for h in home]
    retained_mass = sum(sum(row) for row in raw)

    if not math.isfinite(retained_mass) or retained_mass <= 0:
        raise ValueError("Could not construct a valid score distribution.")

    matrix = [
        [value / retained_mass for value in row]
        for row in raw
    ]

    home_win = draw = away_win = 0.0
    btts = 0.0
    totals = {1.5: 0.0, 2.5: 0.0, 3.5: 0.0}

    for h, row in enumerate(matrix):
        for a, probability in enumerate(row):
            if h > a:
                home_win += probability
            elif h == a:
                draw += probability
            else:
                away_win += probability

            if h > 0 and a > 0:
                btts += probability

            for line in totals:
                if h + a > line:
                    totals[line] += probability

    ranked = sorted(
        (
            {
                "home_goals": h,
                "away_goals": a,
                "probability": matrix[h][a],
            }
            for h in range(max_goals + 1)
            for a in range(max_goals + 1)
        ),
        key=lambda item: item["probability"],
        reverse=True,
    )

    return {
        "status": "ANALYSIS_ONLY",
        "home_team": home_team.strip(),
        "away_team": away_team.strip(),
        "expected_goals": {
            "home": home_rate,
            "away": away_rate,
        },
        "probabilities": {
            "home_win": home_win,
            "draw": draw,
            "away_win": away_win,
            "btts_yes": btts,
            "btts_no": 1.0 - btts,
            "over_1_5": totals[1.5],
            "over_2_5": totals[2.5],
            "over_3_5": totals[3.5],
        },
        "top_correct_scores": ranked[:5],
        "score_matrix": matrix,
        "max_goals_per_team": max_goals,
        "truncated_probability_mass": max(0.0, 1.0 - retained_mass),
        "execution": False,
        "execution_authorized": False,
    }


def evaluate_predictions(predictions):
    """
    Evaluate already-generated predictions against known outcomes.

    Each record must contain actual_outcome (home/draw/away) and a
    probabilities mapping. The caller is responsible for temporal separation
    between training data and evaluation fixtures.
    """
    if not isinstance(predictions, list) or not predictions:
        raise ValueError("predictions must be a non-empty list.")

    labels = ("home", "draw", "away")
    brier_total = 0.0
    log_loss_total = 0.0

    for index, item in enumerate(predictions):
        if not isinstance(item, dict):
            raise ValueError(f"Prediction {index} must be an object.")

        outcome = item.get("actual_outcome")
        if outcome not in labels:
            raise ValueError(f"Prediction {index} has an invalid outcome.")

        probabilities = item.get("probabilities")
        if not isinstance(probabilities, dict):
            raise ValueError(f"Prediction {index} requires probabilities.")

        values = [
            _number(probabilities.get(label), f"{label} probability")
            for label in labels
        ]
        if any(value > 1 for value in values):
            raise ValueError("Probabilities cannot exceed 1.")
        if abs(sum(values) - 1.0) > 1e-6:
            raise ValueError("1X2 probabilities must sum to 1.")

        for label, probability in zip(labels, values):
            observed = 1.0 if label == outcome else 0.0
            brier_total += (probability - observed) ** 2

        actual_probability = max(values[labels.index(outcome)], 1e-15)
        log_loss_total -= math.log(actual_probability)

    count = len(predictions)
    return {
        "sample_size": count,
        "brier_score": brier_total / count,
        "log_loss": log_loss_total / count,
        "lower_is_better": True,
        "execution": False,
    }
