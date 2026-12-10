"""Normalize and validate historical Aviator multiplier records."""

import math
from datetime import datetime, timezone


def _timestamp(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("observed_at must be a non-empty ISO-8601 timestamp.")

    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("observed_at must be a valid ISO-8601 timestamp.") from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("observed_at must include a timezone.")

    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_record(
    record,
    *,
    platform,
    provider="unspecified",
    source="manual_import",
    game_id="aviator",
):
    if not isinstance(record, dict):
        raise ValueError("Each historical record must be an object.")

    round_id = record.get("round_id")
    if not isinstance(round_id, (str, int)) or isinstance(round_id, bool):
        raise ValueError("round_id must be a string or integer.")

    round_id = str(round_id).strip()
    if not round_id or len(round_id) > 200:
        raise ValueError("round_id must contain between 1 and 200 characters.")

    raw_multiplier = record.get("multiplier")
    if isinstance(raw_multiplier, bool):
        raise ValueError("Multiplier must be numeric.")

    try:
        multiplier = float(raw_multiplier)
    except (TypeError, ValueError):
        raise ValueError("Multiplier must be numeric.") from None

    if not math.isfinite(multiplier) or not 0 < multiplier <= 1_000_000:
        raise ValueError("Multiplier is outside valid bounds.")

    observed_at = _timestamp(
        record.get("observed_at", record.get("timestamp"))
    )

    for name, value in (
        ("platform", platform),
        ("provider", provider),
        ("source", source),
        ("game_id", game_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string.")

    return {
        "platform": platform.strip().lower(),
        "provider": provider.strip(),
        "game_id": game_id.strip().lower(),
        "round_id": round_id,
        "multiplier": multiplier,
        "observed_at": observed_at,
        "source": source.strip(),
    }


def normalize_records(
    records,
    *,
    platform,
    provider="unspecified",
    source="manual_import",
    game_id="aviator",
):
    if not isinstance(records, (list, tuple)) or not records:
        raise ValueError("Provide a non-empty collection of records.")

    if len(records) > 100_000:
        raise ValueError("Import exceeds the 100000-record limit.")

    normalized = []
    seen = {}

    for record in records:
        item = normalize_record(
            record,
            platform=platform,
            provider=provider,
            source=source,
            game_id=game_id,
        )

        # Round identifiers are scoped to a platform and game.
        key = (
            item["platform"],
            item["game_id"],
            item["round_id"],
        )

        if key in seen:
            previous = seen[key]
            if previous["multiplier"] != item["multiplier"]:
                raise ValueError(
                    f"Conflicting multiplier values for round {item['round_id']}."
                )
            continue

        seen[key] = item
        normalized.append(item)

    normalized.sort(key=lambda item: item["observed_at"])
    return normalized
