from __future__ import annotations

from contextlib import contextmanager

import base64
import os
import re
import secrets
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path

import keyring
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SERVICE = "NEXUS-AI-WEB3-VAULT"
MASTER_ACCOUNT = "AES256_MASTER_KEY_V1"

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get(
    "NEXUS_WALLET_VAULT_DB",
    str(ROOT / "memory" / "nexus_wallet_vault.db")
))

EVM_CHAINS = {"ethereum", "bnb", "base"}


def _require_windows_vault():
    backend = keyring.get_keyring()
    if "WinVaultKeyring" not in type(backend).__name__:
        raise RuntimeError(
            "NEXUS wallet vault requires Windows Credential Manager."
        )


def _master_key(create=True):
    _require_windows_vault()

    value = keyring.get_password(SERVICE, MASTER_ACCOUNT)

    if value is None:
        if not create:
            return None

        candidate = base64.urlsafe_b64encode(
            secrets.token_bytes(32)
        ).decode("ascii")

        keyring.set_password(SERVICE, MASTER_ACCOUNT, candidate)
        value = keyring.get_password(SERVICE, MASTER_ACCOUNT) or candidate

    try:
        key = base64.urlsafe_b64decode(value.encode("ascii"))
    except Exception:
        raise RuntimeError("Wallet vault master key is invalid.") from None

    if len(key) != 32:
        raise RuntimeError("Wallet vault master key has an invalid length.")

    return key


@contextmanager
def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=15000")

    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()

def initialize_vault():
    _master_key(create=True)

    with _connect() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS wallet_vault_wallets (
                wallet_id TEXT PRIMARY KEY,
                chain TEXT NOT NULL,
                address TEXT NOT NULL,
                label TEXT NOT NULL,
                nonce BLOB NOT NULL,
                encrypted_secret BLOB NOT NULL,
                created_at INTEGER NOT NULL,
                UNIQUE(chain, address)
            )
        """)
    return wallet_vault_status()


def _validate_label(label):
    if label is None:
        return ""

    if not isinstance(label, str):
        raise ValueError("Wallet label must be text.")

    label = label.strip()

    if len(label) > 80 or any(ord(c) < 32 for c in label):
        raise ValueError("Wallet label must be 80 characters or fewer.")

    return label


def _insert_wallet(chain, address, secret, label=None):
    if chain not in EVM_CHAINS | {"solana"}:
        raise ValueError("Unsupported wallet chain.")

    if not isinstance(secret, bytes) or not secret:
        raise ValueError("Invalid wallet secret.")

    label = _validate_label(label)
    wallet_id = uuid.uuid4().hex
    nonce = secrets.token_bytes(12)

    aad = (
        f"NEXUS-AI-WALLET-V1:{wallet_id}:{chain}:{address}"
    ).encode("utf-8")

    encrypted = AESGCM(_master_key()).encrypt(
        nonce,
        secret,
        aad
    )

    try:
        with _connect() as connection:
            connection.execute("""
                INSERT INTO wallet_vault_wallets
                (wallet_id, chain, address, label, nonce,
                 encrypted_secret, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                wallet_id,
                chain,
                address,
                label,
                nonce,
                encrypted,
                int(time.time())
            ))
    except sqlite3.IntegrityError:
        raise ValueError(
            "This wallet is already registered in the vault."
        ) from None

    return {
        "wallet_id": wallet_id,
        "chain": chain,
        "address": address,
        "label": label,
        "encrypted": True,
        "private_key_exposed": False,
    }


def import_evm_private_key(private_key, chain="ethereum", label=None):
    if chain not in EVM_CHAINS:
        raise ValueError("Supported EVM chains: ethereum, bnb, base.")

    if not isinstance(private_key, str):
        raise ValueError("Private key input is invalid.")

    value = private_key.strip()
    if value.startswith("0x"):
        value = value[2:]

    if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError("Invalid EVM private key format.")

    from eth_account import Account

    secret = bytearray.fromhex(value)
    try:
        account = Account.from_key(bytes(secret))
        return _insert_wallet(
            chain,
            account.address,
            bytes(secret),
            label
        )
    finally:
        secret[:] = b"\0" * len(secret)


def import_solana_keypair(secret_key, label=None):
    if not isinstance(secret_key, str) or not secret_key.strip():
        raise ValueError("Solana keypair input is missing.")

    from solders.keypair import Keypair

    try:
        keypair = Keypair.from_base58_string(secret_key.strip())
        secret = keypair.to_bytes()
        address = str(keypair.pubkey())
    except Exception:
        raise ValueError("Invalid Solana keypair format.") from None

    return _insert_wallet("solana", address, secret, label)


def _read_clipboard():
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Get-Clipboard -Raw"
        ],
        capture_output=True,
        text=True,
        check=True
    )

    value = result.stdout.strip()
    if not value:
        raise ValueError("Clipboard is empty.")

    return value


def import_evm_from_clipboard(chain="ethereum", label=None):
    return import_evm_private_key(
        _read_clipboard(),
        chain=chain,
        label=label
    )


def import_solana_from_clipboard(label=None):
    return import_solana_keypair(
        _read_clipboard(),
        label=label
    )


def _get_record(wallet_id):
    if not isinstance(wallet_id, str) or not wallet_id:
        raise ValueError("Wallet ID is required.")

    with _connect() as connection:
        row = connection.execute("""
            SELECT wallet_id, chain, address, label, nonce,
                   encrypted_secret, created_at
            FROM wallet_vault_wallets
            WHERE wallet_id = ?
        """, (wallet_id,)).fetchone()

    if row is None:
        raise KeyError("Wallet was not found.")

    return row


def _decrypt_record(row):
    aad = (
        f"NEXUS-AI-WALLET-V1:{row['wallet_id']}:"
        f"{row['chain']}:{row['address']}"
    ).encode("utf-8")

    return AESGCM(_master_key(create=False)).decrypt(
        row["nonce"],
        row["encrypted_secret"],
        aad
    )


def verify_wallet(wallet_id):
    row = _get_record(wallet_id)

    try:
        secret = _decrypt_record(row)

        if row["chain"] in EVM_CHAINS:
            from eth_account import Account
            address = Account.from_key(secret).address
            return address.lower() == row["address"].lower()

        if row["chain"] == "solana":
            from solders.keypair import Keypair
            keypair = Keypair.from_bytes(secret)
            return str(keypair.pubkey()) == row["address"]

        return False
    except Exception:
        return False


def list_wallets():
    with _connect() as connection:
        rows = connection.execute("""
            SELECT wallet_id, chain, address, label, created_at
            FROM wallet_vault_wallets
            ORDER BY created_at DESC
        """).fetchall()

    return [
        {
            "wallet_id": row["wallet_id"],
            "chain": row["chain"],
            "address": row["address"],
            "label": row["label"],
            "created_at": row["created_at"],
            "private_key_exposed": False,
        }
        for row in rows
    ]


def wallet_vault_status():
    _require_windows_vault()
    key_exists = keyring.get_password(SERVICE, MASTER_ACCOUNT) is not None

    count = 0
    if DB_PATH.exists():
        with _connect() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM wallet_vault_wallets"
            ).fetchone()[0]

    return {
        "status": "READY" if key_exists else "NOT_INITIALIZED",
        "storage": "Windows Credential Manager + AES-256-GCM",
        "master_key_protected": key_exists,
        "wallet_count": count,
        "private_keys_returned_by_api": False,
        "transaction_signing_enabled": False,
    }