from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from contextlib import closing

from pathlib import Path
from typing import Any, Iterable


CHANNELS = frozenset({
    "dashboard", "desktop", "telegram", "discord", "ntfy", "web_push"
})

DEFAULT_TTL_SECONDS = 7 * 24 * 60 * 60
MAX_PAYLOAD_BYTES = 8192
MAX_MESSAGE_LENGTH = 2000


def _database_path() -> Path:
    configured = os.environ.get("NEXUS_NOTIFICATIONS_DB")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "memory" / "nexus_notifications.db"


def _connect() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        str(path),
        timeout=15,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def _now() -> int:
    return int(time.time())


def _validate_user_id(user_id: int) -> int:
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("user_id must be a positive integer")
    return user_id


def _validate_text(value: str, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"{field} must contain 1..{limit} characters")
    return value


def _validate_payload(payload: dict[str, Any] | None) -> str:
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")

    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("payload must contain valid JSON values") from exc

    if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ValueError("payload exceeds the size limit")

    return encoded


def initialize() -> None:
    """Create or migrate the notification database idempotently."""
    with closing(_connect()) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at INTEGER NOT NULL
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                event_id TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                read_at INTEGER,
                UNIQUE(user_id, event_id)
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_notifications_user_created
            ON notifications(user_id, created_at DESC)
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS notification_preferences (
                user_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                channel TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0
                    CHECK(enabled IN (0, 1)),
                updated_at INTEGER NOT NULL,
                PRIMARY KEY(user_id, category, channel)
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS notification_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                notification_id INTEGER NOT NULL,
                channel TEXT NOT NULL,
                delivery_key TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(status IN (
                        'pending', 'processing', 'delivered',
                        'failed', 'expired'
                    )),
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 5,
                next_attempt_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                lease_until INTEGER,
                lease_token TEXT,
                last_error TEXT,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                UNIQUE(user_id, channel, delivery_key),
                FOREIGN KEY(notification_id)
                    REFERENCES notifications(id) ON DELETE CASCADE
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_outbox_due
            ON notification_outbox(status, next_attempt_at, expires_at)
        """)

        # Idempotent migration for databases created before lease tokens.
        outbox_columns = {
            row["name"]
            for row in db.execute(
                "PRAGMA table_info(notification_outbox)"
            ).fetchall()
        }

        if "lease_token" not in outbox_columns:
            db.execute(
                "ALTER TABLE notification_outbox ADD COLUMN lease_token TEXT"
            )

        db.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at) "
            "VALUES(2, ?)",
            (_now(),),
        )

        db.execute("""
            CREATE TABLE IF NOT EXISTS web_push_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                endpoint_hash TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                subscription_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                UNIQUE(user_id, endpoint_hash)
            )
        """)

        db.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(1, ?)",
            (_now(),),
        )


def set_preference(
    user_id: int,
    category: str,
    channel: str,
    enabled: bool,
) -> None:
    user_id = _validate_user_id(user_id)
    category = _validate_text(category, "category", 80)
    if channel not in CHANNELS:
        raise ValueError("Unsupported notification channel")
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be boolean")

    initialize()
    with closing(_connect()) as db:
        db.execute("""
            INSERT INTO notification_preferences
                (user_id, category, channel, enabled, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, category, channel)
            DO UPDATE SET
                enabled=excluded.enabled,
                updated_at=excluded.updated_at
        """, (user_id, category, channel, int(enabled), _now()))


def get_preferences(user_id: int) -> list[dict[str, Any]]:
    user_id = _validate_user_id(user_id)
    initialize()
    with closing(_connect()) as db:
        rows = db.execute("""
            SELECT category, channel, enabled, updated_at
            FROM notification_preferences
            WHERE user_id=?
            ORDER BY category, channel
        """, (user_id,)).fetchall()
    return [dict(row) for row in rows]


def _channel_enabled(
    db: sqlite3.Connection,
    user_id: int,
    category: str,
    channel: str,
) -> bool:
    # Dashboard notifications are always stored in-app.
    if channel == "dashboard":
        return True

    row = db.execute("""
        SELECT enabled FROM notification_preferences
        WHERE user_id=? AND category=? AND channel=?
    """, (user_id, category, channel)).fetchone()

    # External channels are opt-in, never enabled by default.
    return bool(row and row["enabled"] == 1)


def create_notification(
    user_id: int,
    category: str,
    title: str,
    message: str,
    *,
    event_id: str | None = None,
    payload: dict[str, Any] | None = None,
    channels: Iterable[str] = ("dashboard",),
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> dict[str, Any]:
    """Create one user-scoped notification and its opted-in delivery jobs."""
    user_id = _validate_user_id(user_id)
    category = _validate_text(category, "category", 80)
    title = _validate_text(title, "title", 160)
    message = _validate_text(message, "message", MAX_MESSAGE_LENGTH)
    payload_json = _validate_payload(payload)

    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int):
        raise ValueError("ttl_seconds must be an integer")
    if ttl_seconds < 60 or ttl_seconds > 30 * 24 * 60 * 60:
        raise ValueError("ttl_seconds must be between 60 seconds and 30 days")

    if isinstance(channels, (str, bytes)):
        raise ValueError("channels must be a collection of channel names")

    try:
        supplied_channels = list(channels)
    except TypeError:
        raise ValueError("channels must be an iterable of channel names") from None

    if not supplied_channels:
        raise ValueError("At least one notification channel is required")

    if any(
        not isinstance(channel, str) or channel not in CHANNELS
        for channel in supplied_channels
    ):
        raise ValueError("One or more notification channels are invalid")

    selected_channels = set(supplied_channels)

    event_id = event_id or str(uuid.uuid4())
    event_id = _validate_text(event_id, "event_id", 128)

    now = _now()
    expires_at = now + ttl_seconds
    initialize()

    with closing(_connect()) as db:
        db.execute("BEGIN IMMEDIATE")

        existing = db.execute("""
            SELECT id, event_id FROM notifications
            WHERE user_id=? AND event_id=?
        """, (user_id, event_id)).fetchone()

        if existing:
            db.commit()
            return {
                "created": False,
                "duplicate": True,
                "notification_id": existing["id"],
                "event_id": event_id,
            }

        cursor = db.execute("""
            INSERT INTO notifications (
                user_id, event_id, category, title, message,
                payload_json, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id, event_id, category, title, message,
            payload_json, now, expires_at,
        ))
        notification_id = int(cursor.lastrowid)

        for channel in sorted(selected_channels):
            # In-app delivery is the notifications row itself.
            # Do not create a redundant dashboard outbox job.
            if channel == "dashboard":
                continue
            if not _channel_enabled(db, user_id, category, channel):
                continue

            delivery_payload = {
                "event_id": event_id,
                "category": category,
                "title": title,
                "message": message,
                "payload": json.loads(payload_json),
            }

            db.execute("""
                INSERT OR IGNORE INTO notification_outbox (
                    user_id, notification_id, channel, delivery_key,
                    payload_json, status, next_attempt_at,
                    expires_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
            """, (
                user_id, notification_id, channel, event_id,
                json.dumps(delivery_payload, separators=(",", ":")),
                now, expires_at, now, now,
            ))

        db.commit()

    return {
        "created": True,
        "duplicate": False,
        "notification_id": notification_id,
        "event_id": event_id,
    }


def list_notifications(
    user_id: int,
    *,
    limit: int = 50,
    unread_only: bool = False,
) -> list[dict[str, Any]]:
    user_id = _validate_user_id(user_id)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")

    initialize()
    query = """
        SELECT id, event_id, category, title, message, payload_json,
               created_at, expires_at, read_at
        FROM notifications
        WHERE user_id=? AND expires_at>?
    """
    args: list[Any] = [user_id, _now()]

    if unread_only:
        query += " AND read_at IS NULL"

    query += " ORDER BY created_at DESC, id DESC LIMIT ?"
    args.append(limit)

    with closing(_connect()) as db:
        rows = db.execute(query, args).fetchall()

    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results


def mark_read(user_id: int, notification_id: int) -> bool:
    user_id = _validate_user_id(user_id)
    if isinstance(notification_id, bool) or not isinstance(notification_id, int):
        raise ValueError("notification_id must be an integer")

    initialize()
    with closing(_connect()) as db:
        cursor = db.execute("""
            UPDATE notifications SET read_at=?
            WHERE id=? AND user_id=? AND read_at IS NULL
        """, (_now(), notification_id, user_id))
        return cursor.rowcount == 1


def claim_outbox(
    *,
    limit: int = 20,
    lease_seconds: int = 120,
) -> list[dict[str, Any]]:
    """Atomically lease due jobs; a worker must complete or release each lease."""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be an integer")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")

    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int):
        raise ValueError("lease_seconds must be an integer")
    if not 10 <= lease_seconds <= 900:
        raise ValueError("lease_seconds must be between 10 and 900")

    now = _now()
    initialize()
    claimed: list[dict[str, Any]] = []

    with closing(_connect()) as db:
        db.execute("BEGIN IMMEDIATE")

        # Recover jobs whose worker lease expired.
        db.execute("""
            UPDATE notification_outbox
            SET status='pending', lease_until=NULL,
                lease_token=NULL, updated_at=?
            WHERE status='processing' AND lease_until<=?
        """, (now, now))

        db.execute("""
            UPDATE notification_outbox
            SET status='expired', updated_at=?
            WHERE status IN ('pending', 'failed')
              AND expires_at<=?
        """, (now, now))

        rows = db.execute("""
            SELECT id FROM notification_outbox
            WHERE status='pending'
              AND next_attempt_at<=?
              AND expires_at>?
              AND attempts<max_attempts
            ORDER BY next_attempt_at, id
            LIMIT ?
        """, (now, now, limit)).fetchall()

        for row in rows:
            job_id = int(row["id"])
            lease_token = uuid.uuid4().hex

            updated = db.execute("""
                UPDATE notification_outbox
                SET status='processing', lease_until=?,
                    lease_token=?, attempts=attempts+1, updated_at=?
                WHERE id=? AND status='pending'
            """, (now + lease_seconds, lease_token, now, job_id))

            if updated.rowcount != 1:
                continue

            job = db.execute("""
                SELECT id, user_id, notification_id, channel,
                       delivery_key, payload_json, attempts, max_attempts,
                       expires_at, lease_until, lease_token
                FROM notification_outbox WHERE id=?
            """, (job_id,)).fetchone()

            item = dict(job)
            item["payload"] = json.loads(item.pop("payload_json"))
            claimed.append(item)

        db.commit()

    return claimed


def complete_delivery(
    job_id: int,
    *,
    lease_token: str,
    success: bool,
    error: str | None = None,
) -> bool:
    """Complete only the exact lease currently owned by this worker."""

    if isinstance(job_id, bool) or not isinstance(job_id, int) or job_id <= 0:
        raise ValueError("job_id must be a positive integer")
    if not isinstance(lease_token, str) or not lease_token:
        raise ValueError("lease_token is required")
    if not isinstance(success, bool):
        raise ValueError("success must be boolean")

    now = _now()
    safe_error = None
    if error is not None:
        # Do not store provider response bodies or credential-bearing URLs.
        safe_error = str(error).replace("\n", " ")[:300]

    initialize()
    with closing(_connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""
            SELECT attempts, max_attempts, expires_at, status, lease_token
            FROM notification_outbox WHERE id=?
        """, (job_id,)).fetchone()

        if (
            not row
            or row["status"] != "processing"
            or row["lease_token"] != lease_token
        ):
            db.commit()
            return False

        if success:
            db.execute("""
                UPDATE notification_outbox
                SET status='delivered', lease_until=NULL,
                    lease_token=NULL, last_error=NULL, updated_at=?
                WHERE id=? AND status='processing'
            """, (now, job_id))
        else:
            if row["expires_at"] <= now:
                status = "expired"
                next_attempt = now
            elif row["attempts"] >= row["max_attempts"]:
                status = "failed"
                next_attempt = now
            else:
                status = "pending"
                delay = min(3600, 15 * (2 ** max(0, row["attempts"] - 1)))
                next_attempt = now + delay

            db.execute("""
                UPDATE notification_outbox
                SET status=?, next_attempt_at=?, lease_until=NULL,
                    lease_token=NULL, last_error=?, updated_at=?
                WHERE id=? AND status='processing'
            """, (status, next_attempt, safe_error, now, job_id))

        db.commit()
        return True


def outbox_status(user_id: int) -> dict[str, int]:
    user_id = _validate_user_id(user_id)
    initialize()
    with closing(_connect()) as db:
        rows = db.execute("""
            SELECT status, COUNT(*) AS count
            FROM notification_outbox
            WHERE user_id=?
            GROUP BY status
        """, (user_id,)).fetchall()
    return {row["status"]: row["count"] for row in rows}


initialize()


# ---------------------------------------------------------------------------
# Web Push subscription management
# ---------------------------------------------------------------------------

import hashlib
from urllib.parse import urlparse


def _validate_push_subscription(subscription: dict[str, Any]) -> tuple[str, str]:
    if not isinstance(subscription, dict):
        raise ValueError("Subscription must be a JSON object")

    endpoint = subscription.get("endpoint")
    keys = subscription.get("keys")

    if (
        not isinstance(endpoint, str)
        or not endpoint.strip()
        or len(endpoint) > 2048
    ):
        raise ValueError("Invalid push endpoint")

    parsed = urlparse(endpoint)
    allowed_hosts = {
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
        "push.services.mozilla.com",
    }

    if (
        parsed.scheme != "https"
        or parsed.hostname not in allowed_hosts
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Push endpoint host is not supported")

    if not isinstance(keys, dict):
        raise ValueError("Push subscription keys are missing")

    p256dh = keys.get("p256dh")
    auth = keys.get("auth")

    if not isinstance(p256dh, str) or not 20 <= len(p256dh) <= 256:
        raise ValueError("Invalid p256dh key")
    if not isinstance(auth, str) or not 8 <= len(auth) <= 128:
        raise ValueError("Invalid auth key")

    encoded = json.dumps(
        subscription,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    if len(encoded.encode("utf-8")) > 4096:
        raise ValueError("Subscription exceeds size limit")

    digest = hashlib.sha256(endpoint.encode("utf-8")).hexdigest()
    return digest, encoded


def save_push_subscription(user_id: int, subscription: dict[str, Any]) -> None:
    user_id = _validate_user_id(user_id)
    endpoint_hash, encoded = _validate_push_subscription(subscription)
    endpoint = subscription["endpoint"]
    now = _now()
    initialize()

    with closing(_connect()) as db:
        db.execute("""
            INSERT INTO web_push_subscriptions (
                user_id, endpoint_hash, endpoint, subscription_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, endpoint_hash)
            DO UPDATE SET
                subscription_json=excluded.subscription_json,
                endpoint=excluded.endpoint,
                updated_at=excluded.updated_at
        """, (
            user_id, endpoint_hash, endpoint, encoded, now, now,
        ))


def list_push_subscriptions(user_id: int) -> list[dict[str, Any]]:
    user_id = _validate_user_id(user_id)
    initialize()

    with closing(_connect()) as db:
        rows = db.execute("""
            SELECT id, endpoint_hash, subscription_json
            FROM web_push_subscriptions
            WHERE user_id=?
            ORDER BY id
        """, (user_id,)).fetchall()

    return [
        {
            "id": row["id"],
            "endpoint_hash": row["endpoint_hash"],
            "subscription": json.loads(row["subscription_json"]),
        }
        for row in rows
    ]


def delete_push_subscription(
    user_id: int,
    endpoint: str | None = None,
    subscription_id: int | None = None,
) -> bool:
    user_id = _validate_user_id(user_id)
    if (endpoint is None) == (subscription_id is None):
        raise ValueError("Provide exactly one endpoint or subscription_id")

    initialize()
    with closing(_connect()) as db:
        if endpoint is not None:
            digest = hashlib.sha256(endpoint.encode("utf-8")).hexdigest()
            cursor = db.execute("""
                DELETE FROM web_push_subscriptions
                WHERE user_id=? AND endpoint_hash=?
            """, (user_id, digest))
        else:
            cursor = db.execute("""
                DELETE FROM web_push_subscriptions
                WHERE user_id=? AND id=?
            """, (user_id, subscription_id))

        return cursor.rowcount == 1


def delete_push_subscription_by_id(
    user_id: int,
    subscription_id: int,
) -> bool:
    """Delete a subscription only when it belongs to the supplied user."""
    return delete_push_subscription(
        user_id,
        subscription_id=subscription_id,
    )
