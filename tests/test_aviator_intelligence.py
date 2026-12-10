import pytest

from integrations.aviator_intelligence.engine import (
    analyze_multipliers,
    monte_carlo_resample,
)


SAMPLE = [1.1, 1.4, 2.0, 1.2, 3.5, 5.0, 1.8, 2.4, 1.05, 8.0]


def test_historical_analysis_returns_distribution_statistics():
    result = analyze_multipliers(SAMPLE)

    assert result["status"] == "HISTORICAL_ANALYSIS_ONLY"
    assert result["sample_size"] == len(SAMPLE)
    assert result["minimum"] == min(SAMPLE)
    assert result["maximum"] == max(SAMPLE)
    assert result["median"] > 0
    assert 0 <= result["threshold_frequencies"]["2.0"]["frequency"] <= 1
    assert result["betting_execution"] is False
    assert "do not establish the next outcome" in result["interpretation_warning"]


def test_threshold_frequency_is_correct():
    result = analyze_multipliers([1, 2, 3, 4])
    assert result["threshold_frequencies"]["2.0"]["count"] == 3
    assert result["threshold_frequencies"]["2.0"]["frequency"] == 0.75


def test_resampling_is_reproducible():
    first = monte_carlo_resample(SAMPLE, simulations=200, seed=7)
    second = monte_carlo_resample(SAMPLE, simulations=200, seed=7)

    assert first == second
    assert first["next_round_prediction"] is None
    assert first["betting_execution"] is False


@pytest.mark.parametrize(
    "sample",
    [
        [],
        [1],
        [0, 1],
        [-1, 2],
        [1, float("nan")],
        [1, float("inf")],
        [1, True],
        ["not-a-number", 2],
    ],
)
def test_invalid_samples_are_rejected(sample):
    with pytest.raises(ValueError):
        analyze_multipliers(sample)


def test_invalid_simulation_count_is_rejected():
    with pytest.raises(ValueError):
        monte_carlo_resample(SAMPLE, simulations=10)


def test_invalid_threshold_is_rejected():
    with pytest.raises(ValueError):
        analyze_multipliers(SAMPLE, thresholds=[-1])


def test_constant_sample_has_no_lag_correlation():
    result = analyze_multipliers([2, 2, 2, 2])
    assert result["lag_one_autocorrelation"] is None


def test_runs_test_excludes_median_ties():
    result = analyze_multipliers([1, 2, 2, 2, 3, 4])
    report = result["runs_test"]

    assert report["ties_excluded"] == 3
    assert report["effective_sample_size"] == 3
    assert report["above_count"] == 2
    assert report["below_count"] == 1
    assert report["approximate_two_sided_p_value"] is None
    assert report["status"] == "INSUFFICIENT_DATA"


def test_runs_test_reports_inference_only_for_sufficient_sample():
    sample = [1.0] * 12 + [3.0] * 12
    result = analyze_multipliers(sample)
    report = result["runs_test"]

    assert report["effective_sample_size"] == 24
    assert report["status"] == "DIAGNOSTIC_AVAILABLE"
    assert report["expected_runs"] is not None
    assert report["variance"] > 0
    assert 0 <= report["approximate_two_sided_p_value"] <= 1


def test_runs_test_handles_constant_sample_without_false_inference():
    result = analyze_multipliers([2, 2, 2, 2])
    report = result["runs_test"]

    assert report["ties_excluded"] == 4
    assert report["effective_sample_size"] == 0
    assert report["approximate_two_sided_p_value"] is None
    assert report["status"] == "ONLY_ONE_GROUP_REPRESENTED"


def test_runs_test_detects_alternating_sequence_runs():
    sample = [1.0, 3.0] * 12
    report = analyze_multipliers(sample)["runs_test"]

    assert report["observed_runs"] == 24
    assert report["status"] == "DIAGNOSTIC_AVAILABLE"


def test_runs_test_does_not_claim_predictive_power():
    result = analyze_multipliers([1.0, 3.0] * 12)

    assert result["betting_execution"] is False
    assert result["runs_test"]["approximate_two_sided_p_value"] is not None
    assert "future predictability" in result["interpretation_warning"]
