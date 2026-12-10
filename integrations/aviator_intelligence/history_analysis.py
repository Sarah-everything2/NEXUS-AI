"""Platform-isolated historical Aviator intelligence."""

from datetime import datetime, timezone

from .engine import analyze_multipliers


def _parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Invalid normalized timestamp.")

    try:
        parsed = datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")
        )
    except ValueError:
        raise ValueError("Invalid normalized timestamp.") from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Normalized timestamps must include a timezone.")

    return parsed.astimezone(timezone.utc)


def analyze_platform_history(records, *, thresholds=(1.5, 2.0, 5.0, 10.0)):
    """Analyze one normalized platform/game history without forecasting."""

    if not isinstance(records, (list, tuple)) or len(records) < 2:
        raise ValueError("At least two normalized records are required.")

    required = {
        "platform", "game_id", "round_id",
        "multiplier", "observed_at", "source",
    }

    parsed_records = []
    seen_rounds = set()

    for item in records:
        if not isinstance(item, dict):
            raise ValueError("Every history record must be an object.")

        if not required.issubset(item):
            raise ValueError("Records must use the normalized Aviator schema.")

        for field in ("platform", "game_id", "round_id", "source"):
            value = item[field]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Invalid normalized {field}.")

        platform = item["platform"].strip().lower()
        game_id = item["game_id"].strip().lower()
        round_id = item["round_id"].strip()

        key = (platform, game_id, round_id)
        if key in seen_rounds:
            raise ValueError("Duplicate round identifiers are not permitted.")
        seen_rounds.add(key)

        timestamp = _parse_timestamp(item["observed_at"])

        parsed_records.append((timestamp, item))

    platforms = {item["platform"].strip().lower() for _, item in parsed_records}
    games = {item["game_id"].strip().lower() for _, item in parsed_records}

    if len(platforms) != 1:
        raise ValueError("Records must belong to exactly one platform.")

    if len(games) != 1:
        raise ValueError("Records must belong to exactly one game.")

    # Sort using timezone-normalized datetime objects, not timestamp strings.
    parsed_records.sort(key=lambda entry: entry[0])

    ordered = [item for _, item in parsed_records]
    timestamps = [timestamp for timestamp, _ in parsed_records]

    multipliers = [item["multiplier"] for item in ordered]
    statistics = analyze_multipliers(
        multipliers,
        thresholds=thresholds,
    )

    intervals = [
        (later - earlier).total_seconds()
        for earlier, later in zip(timestamps, timestamps[1:])
    ]

    positive_intervals = [value for value in intervals if value > 0]
    duplicate_timestamps = len(intervals) - len(positive_intervals)

    sources = sorted({item["source"].strip() for item in ordered})
    providers = sorted({
        item.get("provider", "unspecified")
        for item in ordered
    })

    warnings = []

    if len(ordered) < 100:
        warnings.append("SMALL_SAMPLE: fewer than 100 historical rounds.")

    if len(ordered) < 30:
        warnings.append(
            "VERY_SMALL_SAMPLE: statistical diagnostics are limited."
        )

    if duplicate_timestamps:
        warnings.append(
            "DUPLICATE_TIMESTAMPS: multiple rounds share timestamps."
        )

    if positive_intervals:
        sorted_intervals = sorted(positive_intervals)
        median_interval = sorted_intervals[len(sorted_intervals) // 2]

        large_gaps = [
            value for value in positive_intervals
            if value > max(300.0, median_interval * 10)
        ]
    else:
        median_interval = None
        large_gaps = []

    if large_gaps:
        warnings.append(
            "TIMESTAMP_GAPS: unusually large observation gaps detected."
        )

    if len(sources) > 1:
        warnings.append(
            "MULTIPLE_SOURCES: history combines multiple import sources."
        )

    return {
        "status": "HISTORICAL_PLATFORM_ANALYSIS",
        "platform": next(iter(platforms)),
        "game_id": next(iter(games)),
        "providers": providers,
        "sources": sources,
        "sample_size": len(ordered),
        "first_observed_at": ordered[0]["observed_at"],
        "last_observed_at": ordered[-1]["observed_at"],
        "median_observation_interval_seconds": median_interval,
        "duplicate_timestamp_count": duplicate_timestamps,
        "large_timestamp_gap_count": len(large_gaps),
        "data_quality_warnings": warnings,
        "statistics": statistics,
        "next_round_prediction": None,
        "betting_execution": False,
    }
