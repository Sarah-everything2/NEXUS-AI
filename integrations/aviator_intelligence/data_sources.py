"""Read-only CSV and JSON historical Aviator data imports."""

import csv
import json
from pathlib import Path

from .normalization import normalize_records


def load_history(
    path,
    *,
    platform,
    provider="unspecified",
    game_id="aviator",
):
    file_path = Path(path)

    if not file_path.is_file():
        raise FileNotFoundError(f"History file not found: {file_path}")

    if file_path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("History file exceeds the 20 MB import limit.")

    suffix = file_path.suffix.lower()

    if suffix == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            records = list(csv.DictReader(handle))
    elif suffix == ".json":
        with file_path.open("r", encoding="utf-8-sig") as handle:
            payload = json.load(handle)

        if isinstance(payload, dict):
            records = payload.get("records")
        else:
            records = payload
    else:
        raise ValueError("Only CSV and JSON history files are supported.")

    if not isinstance(records, list):
        raise ValueError("History file must contain a list of records.")

    return normalize_records(
        records,
        platform=platform,
        provider=provider,
        source=f"file_import:{file_path.name}",
        game_id=game_id,
    )
