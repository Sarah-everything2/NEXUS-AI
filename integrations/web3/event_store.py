import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "memory" / "nexus_memory.db"
CHAINS = {"solana", "bnb", "ethereum", "base"}
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
EVENT_RE = re.compile(r"^[A-Za-z0-9:_-]{1,256}$")
MAX_BATCH = 500
MAX_PAYLOAD = 16384


def _scope(chain, stream):
    if chain not in CHAINS:
        raise ValueError("Unsupported chain.")
    if not isinstance(stream, str) or not NAME_RE.fullmatch(stream):
        raise ValueError("Invalid stream.")


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=5)
    con.execute("PRAGMA busy_timeout=5000")
    return con


from contextlib import contextmanager


@contextmanager
def _connection():
    con = _connect()
    try:
        with con:
            yield con
    finally:
        con.close()


def initialize():
    with _connection() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS web3_chain_cursors (
            chain TEXT NOT NULL, stream TEXT NOT NULL,
            cursor INTEGER NOT NULL CHECK(cursor >= 0),
            updated_at TEXT NOT NULL, PRIMARY KEY(chain, stream))""")
        con.execute("""CREATE TABLE IF NOT EXISTS web3_seen_events (
            chain TEXT NOT NULL, stream TEXT NOT NULL, event_id TEXT NOT NULL,
            block_height INTEGER NOT NULL CHECK(block_height >= 0),
            payload_json TEXT NOT NULL, observed_at TEXT NOT NULL,
            PRIMARY KEY(chain, stream, event_id))""")
        con.execute("""CREATE INDEX IF NOT EXISTS idx_web3_events_height
            ON web3_seen_events(chain, stream, block_height)""")


def get_cursor(chain, stream):
    _scope(chain, stream)
    initialize()
    with _connection() as con:
        row = con.execute(
            "SELECT cursor FROM web3_chain_cursors WHERE chain=? AND stream=?",
            (chain, stream)).fetchone()
    return None if row is None else row[0]


def commit_batch(chain, stream, events, next_cursor):
    _scope(chain, stream)
    if isinstance(next_cursor, bool) or not isinstance(next_cursor, int) or next_cursor < 0:
        raise ValueError("Invalid cursor.")
    if not isinstance(events, (list, tuple)) or len(events) > MAX_BATCH:
        raise ValueError("Invalid event batch.")

    now = datetime.now(timezone.utc).isoformat()
    prepared = []
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("Event must be an object.")
        event_id = event.get("event_id")
        height = event.get("block_height")
        payload = event.get("payload", {})
        if not isinstance(event_id, str) or not EVENT_RE.fullmatch(event_id):
            raise ValueError("Invalid event ID.")
        if isinstance(height, bool) or not isinstance(height, int) or not 0 <= height <= next_cursor:
            raise ValueError("Invalid event height.")
        if not isinstance(payload, dict):
            raise ValueError("Invalid event payload.")
        try:
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":"))
        except (TypeError, ValueError):
            raise ValueError("Payload is not valid JSON data.") from None
        if len(encoded.encode("utf-8")) > MAX_PAYLOAD:
            raise ValueError("Payload exceeds 16 KB.")
        prepared.append((event_id, height, encoded, now))

    initialize()
    inserted = 0
    with _connection() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT cursor FROM web3_chain_cursors WHERE chain=? AND stream=?",
            (chain, stream)).fetchone()
        if row is not None and next_cursor < row[0]:
            raise ValueError("Cursor cannot move backwards.")

        for event_id, height, payload, timestamp in prepared:
            result = con.execute("""INSERT OR IGNORE INTO web3_seen_events
                (chain, stream, event_id, block_height, payload_json, observed_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (chain, stream, event_id, height, payload, timestamp))
            inserted += result.rowcount

        con.execute("""INSERT INTO web3_chain_cursors
            (chain, stream, cursor, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(chain, stream) DO UPDATE SET
            cursor=excluded.cursor, updated_at=excluded.updated_at""",
            (chain, stream, next_cursor, now))

    return {"status": "COMMITTED", "inserted": inserted,
            "duplicates": len(prepared) - inserted, "cursor": next_cursor}


def list_events(chain, stream, limit=100):
    _scope(chain, stream)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("Invalid limit.")
    initialize()
    with _connection() as con:
        rows = con.execute("""SELECT event_id, block_height, payload_json, observed_at
            FROM web3_seen_events WHERE chain=? AND stream=?
            ORDER BY block_height DESC, observed_at DESC LIMIT ?""",
            (chain, stream, limit)).fetchall()
    return [{"event_id": r[0], "block_height": r[1],
             "payload": json.loads(r[2]), "observed_at": r[3]} for r in rows]
