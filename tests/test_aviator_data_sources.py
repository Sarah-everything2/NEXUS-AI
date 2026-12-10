import csv
import json

import pytest

from integrations.aviator_intelligence.normalization import normalize_records
from integrations.aviator_intelligence.data_sources import load_history
from integrations.aviator_intelligence.platform_adapters.sportybet import (
    SportyBetAviatorAdapter,
)


RECORD = {
    "round_id": "round-001",
    "multiplier": "2.45",
    "observed_at": "2026-12-07T10:00:00Z",
}


def test_normalization_adds_platform_provenance():
    result = normalize_records(
        [RECORD],
        platform="SportyBet",
        source="test_import",
    )

    assert result[0]["platform"] == "sportybet"
    assert result[0]["round_id"] == "round-001"
    assert result[0]["multiplier"] == 2.45
    assert result[0]["source"] == "test_import"


def test_duplicate_identical_round_is_removed():
    result = normalize_records(
        [RECORD, RECORD],
        platform="sportybet",
    )
    assert len(result) == 1


def test_conflicting_duplicate_round_is_rejected():
    conflicting = {**RECORD, "multiplier": 3.0}

    with pytest.raises(ValueError, match="Conflicting"):
        normalize_records(
            [RECORD, conflicting],
            platform="sportybet",
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"round_id": ""},
        {"round_id": True},
        {"multiplier": 0},
        {"multiplier": -1},
        {"multiplier": "invalid"},
        {"multiplier": float("nan")},
        {"multiplier": float("inf")},
        {"observed_at": "2026-12-07T10:00:00"},
        {"observed_at": "invalid"},
    ],
)
def test_invalid_record_is_rejected(changes):
    record = {**RECORD, **changes}

    with pytest.raises(ValueError):
        normalize_records([record], platform="sportybet")


def test_records_are_sorted_chronologically():
    later = {
        **RECORD,
        "round_id": "round-002",
        "observed_at": "2026-12-07T12:00:00Z",
    }

    result = normalize_records(
        [later, RECORD],
        platform="sportybet",
    )

    assert result[0]["round_id"] == "round-001"
    assert result[1]["round_id"] == "round-002"


def test_json_import(tmp_path):
    path = tmp_path / "history.json"
    path.write_text(json.dumps([RECORD]), encoding="utf-8")

    result = load_history(path, platform="sportybet")

    assert len(result) == 1
    assert result[0]["platform"] == "sportybet"


def test_csv_import(tmp_path):
    path = tmp_path / "history.csv"

    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["round_id", "multiplier", "observed_at"],
        )
        writer.writeheader()
        writer.writerow(RECORD)

    result = load_history(path, platform="sportybet")

    assert len(result) == 1
    assert result[0]["multiplier"] == 2.45


def test_sportybet_adapter_preserves_platform_identity(tmp_path):
    path = tmp_path / "history.json"
    path.write_text(json.dumps([RECORD]), encoding="utf-8")

    result = SportyBetAviatorAdapter().import_file(path)

    assert result[0]["platform"] == "sportybet"
    assert result[0]["game_id"] == "aviator"
    assert result[0]["source"].startswith("file_import:")


def test_missing_file_is_rejected(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_history(
            tmp_path / "missing.json",
            platform="sportybet",
        )


def test_unsupported_file_format_is_rejected(tmp_path):
    path = tmp_path / "history.txt"
    path.write_text("invalid", encoding="utf-8")

    with pytest.raises(ValueError, match="Only CSV and JSON"):
        load_history(path, platform="sportybet")
