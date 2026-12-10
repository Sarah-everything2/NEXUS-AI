import pytest

from integrations.aviator_intelligence.normalization import normalize_records
from integrations.aviator_intelligence.history_analysis import (
    analyze_platform_history,
)


def make_history(platform="sportybet", count=40):
    records = [
        {
            "round_id": f"round-{index}",
            "multiplier": 1.2 + (index % 7),
            "observed_at": f"2026-12-07T{index // 60:02d}:{index % 60:02d}:00Z",
        }
        for index in range(count)
    ]

    return normalize_records(records, platform=platform)


def test_platform_history_uses_shared_statistical_engine():
    result = analyze_platform_history(make_history())

    assert result["status"] == "HISTORICAL_PLATFORM_ANALYSIS"
    assert result["platform"] == "sportybet"
    assert result["game_id"] == "aviator"
    assert result["sample_size"] == 40
    assert result["statistics"]["status"] == "HISTORICAL_ANALYSIS_ONLY"
    assert result["betting_execution"] is False
    assert result["next_round_prediction"] is None


def test_small_sample_is_flagged():
    result = analyze_platform_history(make_history(count=10))

    assert any(
        warning.startswith("SMALL_SAMPLE")
        for warning in result["data_quality_warnings"]
    )


def test_mixed_platforms_are_rejected():
    first = make_history("sportybet", 3)
    second = make_history("other_platform", 3)

    with pytest.raises(ValueError, match="exactly one platform"):
        analyze_platform_history(first + second)


def test_mixed_games_are_rejected():
    records = make_history(count=3)
    records[1] = {**records[1], "game_id": "different_game"}

    with pytest.raises(ValueError, match="exactly one game"):
        analyze_platform_history(records)


def test_duplicate_timestamps_are_reported():
    records = make_history(count=3)
    records[1] = {
        **records[1],
        "observed_at": records[0]["observed_at"],
    }

    result = analyze_platform_history(records)

    assert result["duplicate_timestamp_count"] == 1
    assert any(
        warning.startswith("DUPLICATE_TIMESTAMPS")
        for warning in result["data_quality_warnings"]
    )


def test_source_provenance_is_reported():
    records = make_history(count=3)
    records[1] = {**records[1], "source": "second_import"}

    result = analyze_platform_history(records)

    assert len(result["sources"]) == 2
    assert "MULTIPLE_SOURCES: history combines multiple import sources." in (
        result["data_quality_warnings"]
    )


def test_empty_or_too_small_history_is_rejected():
    with pytest.raises(ValueError):
        analyze_platform_history([])

    with pytest.raises(ValueError):
        analyze_platform_history(make_history(count=1))
