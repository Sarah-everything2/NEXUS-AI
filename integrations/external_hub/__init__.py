"""Shared NEXUS external integration foundation."""
from pathlib import Path
import json
import time

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
DATA = ROOT / "data" / "external_hub"

def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default

def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)

def emit_event(event_type, details):
    DATA.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": int(time.time()),
        "type": str(event_type),
        "details": details
    }
    with (DATA / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
    return record
