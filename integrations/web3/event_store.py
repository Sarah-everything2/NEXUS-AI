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

# Persistent wallet intelligence storage.
WALLET_EVM_ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
WALLET_SOL_ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
WALLET_SOL_SIGNATURE_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{64,88}$")
WALLET_EVM_SIGNATURE_RE = re.compile(r"^0x[a-fA-F0-9]{64}$")


def initialize_wallet_intelligence():
    """Create separate, persistent wallet tables without altering event data."""
    initialize()
    with _connection() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS web3_wallet_profiles (
            chain TEXT NOT NULL,
            wallet TEXT NOT NULL,
            label TEXT,
            source TEXT NOT NULL,
            tags_json TEXT NOT NULL,
            watchlisted INTEGER NOT NULL DEFAULT 0
                CHECK(watchlisted IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(chain, wallet)
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS web3_wallet_activity (
            chain TEXT NOT NULL,
            signature TEXT NOT NULL,
            wallet TEXT NOT NULL,
            mint TEXT NOT NULL,
            block_height INTEGER NOT NULL CHECK(block_height >= 0),
            raw_delta TEXT NOT NULL,
            decimals INTEGER NOT NULL CHECK(decimals BETWEEN 0 AND 30),
            activity TEXT NOT NULL CHECK(activity IN (
                'TOKEN_BALANCE_INCREASE',
                'TOKEN_BALANCE_DECREASE'
            )),
            observed_at TEXT NOT NULL,
            PRIMARY KEY(chain, signature, wallet, mint)
        )""")
        con.execute("""CREATE INDEX IF NOT EXISTS idx_wallet_activity_lookup
            ON web3_wallet_activity(chain, wallet, block_height DESC)""")
        con.execute("""CREATE TABLE IF NOT EXISTS web3_wallet_transfers (
            chain TEXT NOT NULL CHECK(chain IN ('ethereum', 'bnb', 'base')),
            stream TEXT NOT NULL,
            event_id TEXT NOT NULL,
            tx_hash TEXT,
            log_index INTEGER CHECK(log_index IS NULL OR log_index >= 0),
            wallet TEXT NOT NULL,
            contract TEXT NOT NULL,
            direction TEXT NOT NULL CHECK(direction IN ('INCOMING', 'OUTGOING')),
            amount_raw TEXT NOT NULL,
            decimals INTEGER CHECK(decimals IS NULL OR decimals BETWEEN 0 AND 30),
            block_height INTEGER NOT NULL CHECK(block_height >= 0),
            observed_at TEXT NOT NULL,
            PRIMARY KEY(chain, stream, event_id, wallet)
        )""")
        con.execute("""CREATE INDEX IF NOT EXISTS idx_wallet_transfers_lookup
            ON web3_wallet_transfers(chain, wallet, block_height DESC)""")


def _validate_wallet_address(chain, address, *, token=False):
    if not isinstance(address, str) or not address:
        raise ValueError("Invalid wallet or token address.")

    if chain == "solana":
        valid = bool(WALLET_SOL_ADDRESS_RE.fullmatch(address))
    else:
        valid = bool(WALLET_EVM_ADDRESS_RE.fullmatch(address))

    if not valid:
        raise ValueError("Invalid wallet or token address.")

    return address if chain == "solana" else address.lower()


def upsert_wallet_profile(
    chain,
    wallet,
    *,
    label=None,
    source="manual",
    tags=None,
    watchlisted=False,
):
    """Create or update a persistent wallet profile."""
    if chain not in CHAINS:
        raise ValueError("Unsupported chain.")

    wallet = _validate_wallet_address(chain, wallet)

    if label is not None and (
        not isinstance(label, str) or len(label) > 80
    ):
        raise ValueError("Invalid wallet label.")

    if not isinstance(source, str) or not source.strip() or len(source) > 40:
        raise ValueError("Invalid wallet profile source.")

    if tags is None:
        tags = []

    if (
        not isinstance(tags, list)
        or len(tags) > 20
        or any(
            not isinstance(tag, str)
            or not tag.strip()
            or len(tag) > 40
            for tag in tags
        )
    ):
        raise ValueError("Invalid wallet tags.")

    if not isinstance(watchlisted, bool):
        raise ValueError("watchlisted must be a boolean.")

    tags_json = json.dumps(
        sorted(set(tag.strip().lower() for tag in tags)),
        ensure_ascii=False,
        allow_nan=False,
    )
    now = datetime.now(timezone.utc).isoformat()

    initialize_wallet_intelligence()

    with _connection() as con:
        con.execute("""INSERT INTO web3_wallet_profiles
            (chain, wallet, label, source, tags_json, watchlisted,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chain, wallet) DO UPDATE SET
                label=excluded.label,
                source=excluded.source,
                tags_json=excluded.tags_json,
                watchlisted=excluded.watchlisted,
                updated_at=excluded.updated_at
            """, (
                chain, wallet, label, source.strip(), tags_json,
                int(watchlisted), now, now,
            ))

    return {
        "status": "SAVED",
        "chain": chain,
        "wallet": wallet,
        "watchlisted": watchlisted,
    }


def list_wallet_profiles(
    chain=None, *, watchlisted_only=False, limit=100, offset=0
):
    """List persistent wallet profiles with stable pagination."""
    if chain is not None and chain not in CHAINS:
        raise ValueError("Unsupported chain.")

    if not isinstance(watchlisted_only, bool):
        raise ValueError("watchlisted_only must be a boolean.")

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500.")

    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a non-negative integer.")

    initialize_wallet_intelligence()

    query = """SELECT chain, wallet, label, source, tags_json,
                      watchlisted, created_at, updated_at
               FROM web3_wallet_profiles"""
    conditions = []
    params = []

    if chain is not None:
        conditions.append("chain=?")
        params.append(chain)

    if watchlisted_only:
        conditions.append("watchlisted=1")

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY updated_at DESC, chain ASC, wallet ASC LIMIT ? OFFSET ?"
    params.extend((limit, offset))

    with _connection() as con:
        rows = con.execute(query, params).fetchall()

    return [{
        "chain": row[0],
        "wallet": row[1],
        "label": row[2],
        "source": row[3],
        "tags": json.loads(row[4]),
        "watchlisted": bool(row[5]),
        "created_at": row[6],
        "updated_at": row[7],
    } for row in rows]


def record_wallet_activity(chain, event):
    """Persist one verified-owner token balance observation."""
    if chain not in CHAINS:
        raise ValueError("Unsupported chain.")

    if not isinstance(event, dict):
        raise ValueError("Wallet activity must be an object.")

    wallet = _validate_wallet_address(chain, event.get("wallet"))
    mint = _validate_wallet_address(chain, event.get("mint"), token=True)

    signature = event.get("signature")
    signature_re = (
        WALLET_SOL_SIGNATURE_RE
        if chain == "solana"
        else WALLET_EVM_SIGNATURE_RE
    )
    if not isinstance(signature, str) or not signature_re.fullmatch(signature):
        raise ValueError("Invalid transaction signature.")

    height = event.get("block_height")
    delta = event.get("raw_delta")
    decimals = event.get("decimals")

    if isinstance(height, bool) or not isinstance(height, int) or height < 0:
        raise ValueError("Invalid block height.")

    if isinstance(delta, bool) or not isinstance(delta, int) or delta == 0:
        raise ValueError("Invalid token balance delta.")

    if (
        isinstance(decimals, bool)
        or not isinstance(decimals, int)
        or not 0 <= decimals <= 30
    ):
        raise ValueError("Invalid token decimals.")

    activity = (
        "TOKEN_BALANCE_INCREASE" if delta > 0
        else "TOKEN_BALANCE_DECREASE"
    )
    now = datetime.now(timezone.utc).isoformat()

    initialize_wallet_intelligence()

    with _connection() as con:
        con.execute("""INSERT OR IGNORE INTO web3_wallet_profiles
            (chain, wallet, label, source, tags_json, watchlisted,
             created_at, updated_at)
            VALUES (?, ?, NULL, 'observed_activity', '[]', 0, ?, ?)
            """, (chain, wallet, now, now))

        result = con.execute("""INSERT OR IGNORE INTO web3_wallet_activity
            (chain, signature, wallet, mint, block_height,
             raw_delta, decimals, activity, observed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                chain, signature, wallet, mint, height,
                str(delta), decimals, activity, now,
            ))

    return {
        "status": "SAVED" if result.rowcount else "DUPLICATE",
        "chain": chain,
        "wallet": wallet,
        "signature": signature,
        "mint": mint,
        "activity": activity,
    }


def record_wallet_transfer(chain, event):
    """Persist a decoded EVM token transfer for one watched wallet."""
    if chain not in {"ethereum", "bnb", "base"}:
        raise ValueError("Wallet transfers are supported only on EVM chains.")

    if not isinstance(event, dict):
        raise ValueError("Wallet transfer must be an object.")

    stream = event.get("stream")
    event_id = event.get("event_id")
    if not isinstance(stream, str) or not NAME_RE.fullmatch(stream):
        raise ValueError("Invalid transfer stream.")
    if not isinstance(event_id, str) or not EVENT_RE.fullmatch(event_id):
        raise ValueError("Invalid transfer event ID.")

    wallet = _validate_wallet_address(chain, event.get("wallet"))
    contract = _validate_wallet_address(chain, event.get("contract"), token=True)

    tx_hash = event.get("tx_hash")
    if tx_hash is not None:
        if not isinstance(tx_hash, str) or not WALLET_EVM_SIGNATURE_RE.fullmatch(tx_hash):
            raise ValueError("Invalid EVM transaction hash.")
        tx_hash = tx_hash.lower()

    log_index = event.get("log_index")
    if log_index is not None and (
        isinstance(log_index, bool)
        or not isinstance(log_index, int)
        or log_index < 0
    ):
        raise ValueError("Invalid log index.")

    direction = event.get("direction")
    if not isinstance(direction, str) or direction not in {"INCOMING", "OUTGOING"}:
        raise ValueError("Invalid transfer direction.")

    amount_raw = event.get("amount_raw")
    if isinstance(amount_raw, bool) or not isinstance(amount_raw, int) or amount_raw < 0:
        raise ValueError("Invalid raw transfer amount.")

    height = event.get("block_height")
    if isinstance(height, bool) or not isinstance(height, int) or height < 0:
        raise ValueError("Invalid transfer block height.")

    decimals = event.get("decimals")
    if decimals is not None and (
        isinstance(decimals, bool)
        or not isinstance(decimals, int)
        or not 0 <= decimals <= 30
    ):
        raise ValueError("Invalid token decimals.")

    now = datetime.now(timezone.utc).isoformat()
    initialize_wallet_intelligence()

    with _connection() as con:
        con.execute("""INSERT OR IGNORE INTO web3_wallet_profiles
            (chain, wallet, label, source, tags_json, watchlisted,
             created_at, updated_at)
            VALUES (?, ?, NULL, 'observed_transfer', '[]', 0, ?, ?)
            """, (chain, wallet, now, now))

        result = con.execute("""INSERT OR IGNORE INTO web3_wallet_transfers
            (chain, stream, event_id, tx_hash, log_index, wallet, contract,
             direction, amount_raw, decimals, block_height, observed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                chain, stream, event_id, tx_hash, log_index, wallet,
                contract, direction, str(amount_raw), decimals, height, now,
            ))

    return {
        "status": "SAVED" if result.rowcount else "DUPLICATE",
        "chain": chain,
        "wallet": wallet,
        "event_id": event_id,
        "direction": direction,
    }


def list_wallet_transfers(chain, wallet, *, limit=100):
    """Retrieve a wallet's persisted EVM token transfer history."""
    if chain not in {"ethereum", "bnb", "base"}:
        raise ValueError("Wallet transfers are supported only on EVM chains.")

    wallet = _validate_wallet_address(chain, wallet)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500.")

    initialize_wallet_intelligence()
    with _connection() as con:
        rows = con.execute("""SELECT stream, event_id, tx_hash, log_index,
            contract, direction, amount_raw, decimals, block_height, observed_at
            FROM web3_wallet_transfers
            WHERE chain=? AND wallet=?
            ORDER BY block_height DESC, observed_at DESC
            LIMIT ?""", (chain, wallet, limit)).fetchall()

    return [{
        "stream": row[0],
        "event_id": row[1],
        "tx_hash": row[2],
        "log_index": row[3],
        "contract": row[4],
        "direction": row[5],
        "amount_raw": int(row[6]),
        "decimals": row[7],
        "block_height": row[8],
        "observed_at": row[9],
    } for row in rows]


def list_wallet_activity(chain, wallet, *, limit=100):
    """Retrieve a wallet's stored token balance observations."""
    if chain not in CHAINS:
        raise ValueError("Unsupported chain.")

    wallet = _validate_wallet_address(chain, wallet)

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500.")

    initialize_wallet_intelligence()

    with _connection() as con:
        rows = con.execute("""SELECT signature, mint, block_height,
            raw_delta, decimals, activity, observed_at
            FROM web3_wallet_activity
            WHERE chain=? AND wallet=?
            ORDER BY block_height DESC, observed_at DESC
            LIMIT ?""", (chain, wallet, limit)).fetchall()

    return [{
        "signature": row[0],
        "mint": row[1],
        "block_height": row[2],
        "raw_delta": int(row[3]),
        "decimals": row[4],
        "activity": row[5],
        "observed_at": row[6],
    } for row in rows]
