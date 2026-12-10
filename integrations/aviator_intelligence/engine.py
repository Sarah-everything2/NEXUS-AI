"""Descriptive analysis of historical crash multipliers.

This module does not predict the next crash, recommend a stake, or execute bets.
"""

import math
import random
from statistics import mean, median, pvariance, pstdev


def _validated_sample(values, minimum=2, maximum=100000):
    if not isinstance(values, (list, tuple)):
        raise ValueError("Multipliers must be a list or tuple.")
    if not minimum <= len(values) <= maximum:
        raise ValueError(
            f"Provide between {minimum} and {maximum} observations."
        )

    sample = []
    for index, value in enumerate(values):
        if isinstance(value, bool):
            raise ValueError(f"Multiplier {index} is invalid.")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Multiplier {index} is invalid.") from None
        if not math.isfinite(number) or not 0 < number <= 1_000_000:
            raise ValueError(f"Multiplier {index} is outside valid bounds.")
        sample.append(number)
    return sample


def _quantile(sorted_values, probability):
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return (
        sorted_values[lower] * (1 - fraction)
        + sorted_values[upper] * fraction
    )


def _longest_streak(flags, target):
    longest = current = 0
    for flag in flags:
        if flag == target:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _runs_test(sample, threshold):
    """Wald-Wolfowitz-style runs diagnostic with threshold ties excluded.

    The approximate p-value assumes independent binary observations under
    the null hypothesis. It is diagnostic only, not evidence of manipulation
    and not a method for predicting future multipliers.
    """
    below = [value < threshold for value in sample if value != threshold]
    n_above = sum(value > threshold for value in sample)
    n_below = sum(value < threshold for value in sample)
    effective_n = n_above + n_below
    ties = len(sample) - effective_n

    runs = 0
    previous = None
    for flag in below:
        if flag != previous:
            runs += 1
            previous = flag

    result = {
        "threshold": threshold,
        "effective_sample_size": effective_n,
        "ties_excluded": ties,
        "above_count": n_above,
        "below_count": n_below,
        "observed_runs": runs,
        "expected_runs": None,
        "variance": None,
        "z_score": None,
        "approximate_two_sided_p_value": None,
        "status": "INSUFFICIENT_DATA",
    }

    if not n_above or not n_below:
        result["status"] = "ONLY_ONE_GROUP_REPRESENTED"
        return result

    expected = 1.0 + (2.0 * n_above * n_below / effective_n)
    variance = (
        2.0 * n_above * n_below
        * (2.0 * n_above * n_below - effective_n)
        / (effective_n ** 2 * (effective_n - 1))
    ) if effective_n > 1 else 0.0

    result["expected_runs"] = expected
    result["variance"] = variance

    if effective_n < 20:
        result["status"] = "INSUFFICIENT_DATA"
        return result

    if variance <= 0:
        result["status"] = "DEGENERATE_VARIANCE"
        return result

    # Continuity correction for the discrete runs distribution.
    z_score = max(0.0, abs(runs - expected) - 0.5) / math.sqrt(variance)
    p_value = math.erfc(z_score / math.sqrt(2.0))

    result.update({
        "z_score": z_score,
        "approximate_two_sided_p_value": min(1.0, max(0.0, p_value)),
        "status": "DIAGNOSTIC_AVAILABLE",
    })
    return result


def analyze_multipliers(values, *, thresholds=(1.5, 2.0, 5.0, 10.0)):
    """Describe a historical multiplier sample without forecasting outcomes."""
    sample = _validated_sample(values)

    if not isinstance(thresholds, (list, tuple)) or not thresholds:
        raise ValueError("thresholds must be a non-empty list or tuple.")

    checked_thresholds = []
    for threshold in thresholds:
        if isinstance(threshold, bool):
            raise ValueError("Thresholds must be positive finite numbers.")
        try:
            threshold = float(threshold)
        except (TypeError, ValueError):
            raise ValueError("Thresholds must be numeric.") from None
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("Thresholds must be positive and finite.")
        checked_thresholds.append(threshold)

    ordered = sorted(sample)
    center = median(sample)

    # Preserve original sequence order but exclude exact median ties.
    non_tied_flags = [
        value > center
        for value in sample
        if value != center
    ]
    runs = 0
    previous = None
    for flag in non_tied_flags:
        if flag != previous:
            runs += 1
            previous = flag

    n_above = sum(value > center for value in sample)
    n_below = sum(value < center for value in sample)
    expected_runs = (
        1.0 + (2.0 * n_above * n_below / (n_above + n_below))
        if n_above and n_below else None
    )

    lag_correlation = None
    left = sample[:-1]
    right = sample[1:]
    left_mean = mean(left)
    right_mean = mean(right)
    numerator = sum(
        (x - left_mean) * (y - right_mean)
        for x, y in zip(left, right)
    )
    denominator = math.sqrt(
        sum((x - left_mean) ** 2 for x in left)
        * sum((y - right_mean) ** 2 for y in right)
    )
    if denominator > 0:
        lag_correlation = numerator / denominator

    runs_report = _runs_test(sample, center)

    return {
        "status": "HISTORICAL_ANALYSIS_ONLY",
        "sample_size": len(sample),
        "minimum": ordered[0],
        "maximum": ordered[-1],
        "mean": mean(sample),
        "median": center,
        "population_variance": pvariance(sample),
        "population_standard_deviation": pstdev(sample),
        "quantiles": {
            "p10": _quantile(ordered, 0.10),
            "p25": _quantile(ordered, 0.25),
            "p50": _quantile(ordered, 0.50),
            "p75": _quantile(ordered, 0.75),
            "p90": _quantile(ordered, 0.90),
            "p95": _quantile(ordered, 0.95),
            "p99": _quantile(ordered, 0.99),
        },
        "threshold_frequencies": {
            str(threshold): {
                "count": sum(value >= threshold for value in sample),
                "frequency": sum(
                    value >= threshold for value in sample
                ) / len(sample),
            }
            for threshold in checked_thresholds
        },
        "longest_streak_at_or_above_median": _longest_streak(
            non_tied_flags, True
        ),
        "longest_streak_below_median": _longest_streak(
            non_tied_flags, False
        ),
        "median_runs_count": runs,
        "median_runs_expected_under_random_order": expected_runs,
        "runs_test": runs_report,
        "lag_one_autocorrelation": lag_correlation,
        "interpretation_warning": (
            "Historical statistics do not establish the next outcome. "
            "Runs-test p-values are approximate diagnostics, not proof of "
            "unfairness, fraud, dependence, or future predictability. "
            "Exact median ties are excluded from the runs test."
        ),
        "betting_execution": False,
    }


def monte_carlo_resample(values, *, simulations=5000, seed=42):
    """
    Bootstrap the historical sample mean by resampling observed values.

    This estimates sampling variability of the historical mean. It is not
    a forecast of future rounds or the next multiplier.
    """
    sample = _validated_sample(values)

    if isinstance(simulations, bool) or not isinstance(simulations, int):
        raise ValueError("simulations must be an integer.")
    if not 100 <= simulations <= 100000:
        raise ValueError("simulations must be between 100 and 100000.")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer.")

    rng = random.Random(seed)
    size = len(sample)
    means = [
        sum(rng.choice(sample) for _ in range(size)) / size
        for _ in range(simulations)
    ]
    means.sort()

    return {
        "status": "RESAMPLING_ANALYSIS_ONLY",
        "simulations": simulations,
        "seed": seed,
        "observed_sample_size": size,
        "observed_sample_mean": mean(sample),
        "bootstrap_mean": mean(means),
        "bootstrap_mean_interval_95": [
            _quantile(means, 0.025),
            _quantile(means, 0.975),
        ],
        "next_round_prediction": None,
        "betting_execution": False,
    }
