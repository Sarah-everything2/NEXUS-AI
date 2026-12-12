from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from integrations.notifications.events import publish_notification


ROOT = Path(__file__).resolve().parents[2]
EVENTS_FILE = ROOT / "reports" / "intelligence" / "notification_events.jsonl"


def _admin_user_ids() -> list[int]:
    from dashboard import auth

    db_path = Path(auth.DB_PATH)
    if not db_path.is_absolute():
        db_path = ROOT / db_path

    if not db_path.is_file():
        raise RuntimeError("Dashboard authentication database is unavailable.")

    with sqlite3.connect(
        f"file:{db_path.as_posix()}?mode=ro",
        uri=True,
        timeout=5,
    ) as db:
        rows = db.execute(
            "SELECT id FROM users WHERE role = ? ORDER BY id",
            ("admin",),
        ).fetchall()

    return [
        int(row[0])
        for row in rows
        if isinstance(row[0], int) and row[0] > 0
    ]


def _safe_text(value: Any, limit: int = 500) -> str:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    return str(value or "").replace("\x00", "")[:limit]


def run_once() -> dict[str, Any]:
    result = {
        "status": "MONITORING",
        "events_seen": 0,
        "notifications_created": 0,
        "duplicates": 0,
        "invalid_events": 0,
        "failed": 0,
        "admin_recipients": 0,
        "external_messages_sent": 0,
    }

    if not EVENTS_FILE.is_file():
        result["status"] = "MONITORING"
        result["message"] = "No workflow event file exists yet."
        return result

    recipients = _admin_user_ids()
    result["admin_recipients"] = len(recipients)

    if not recipients:
        result["status"] = "NEEDS_INPUT"
        result["message"] = "No dashboard administrator is configured."
        return result

    from integrations.notifications.store import initialize

    initialize()

    with EVENTS_FILE.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue

            result["events_seen"] += 1

            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("Event must be a JSON object.")

                event_id = _safe_text(event.get("id"), 200)
                division = _safe_text(event.get("division"), 80)
                status = _safe_text(event.get("status"), 80)
                event_type = _safe_text(event.get("event"), 100)
                timestamp = _safe_text(event.get("timestamp"), 80)

                if not event_id or not division or not status:
                    raise ValueError("Required event fields are missing.")

                title = f"NEXUS {division.title()} - {status}"
                message = (
                    f"{division} workflow status: {status}. "
                    f"Event: {event_type or 'WORKFLOW_STATUS'}."
                )

                # Deliberately exclude arbitrary details from notification
                # payloads. Only safe workflow metadata is forwarded.
                payload = {
                    "source": "nexus_intelligence",
                    "event_id": event_id,
                    "division": division,
                    "status": status,
                    "event": event_type,
                    "timestamp": timestamp,
                }

                for user_id in recipients:
                    published = publish_notification(
                        user_id,
                        "system",
                        title,
                        message,
                        event_id=f"nexus-workflow:{event_id}",
                        payload=payload,
                        channels=("dashboard",),
                    )

                    if published.get("duplicate"):
                        result["duplicates"] += 1
                    elif published.get("created"):
                        result["notifications_created"] += 1
                    else:
                        result["failed"] += 1

            except Exception:
                result["failed"] += 1

    if result["failed"]:
        result["status"] = "DEGRADED"
    else:
        result["status"] = "MONITORING"

    result["message"] = (
        "Workflow events processed through the dashboard notification store."
    )
    return result
