"""Authorized passive security reconnaissance adapter."""

import json
import socket

from datetime import datetime, timezone
from pathlib import Path

from integrations.external_hub import ROOT, read_json, emit_event

ASSETS = ROOT / "data" / "security" / "authorized_assets.json"


def authorization_expiry_status(expires_at):
    """Fail closed when authorization is missing, invalid, or expired."""
    if not isinstance(expires_at, str) or not expires_at.strip():
        return "INVALID"

    try:
        value = datetime.fromisoformat(
            expires_at.strip().replace("Z", "+00:00")
        )

        if value.tzinfo is None:
            return "INVALID"

        if value <= datetime.now(timezone.utc):
            return "EXPIRED"

        return "VALID"
    except (ValueError, TypeError, OverflowError):
        return "INVALID"


def _authorized_asset(hostname):
    data = read_json(ASSETS, {"assets": []})

    if isinstance(data, dict):
        entries = data.get("assets", [])
    elif isinstance(data, list):
        entries = data
    else:
        entries = []

    for item in entries:
        if not isinstance(item, dict):
            continue

        if item.get("hostname", "").lower() != hostname.lower():
            continue

        if not item.get("authorization_reference"):
            return None

        if authorization_expiry_status(item.get("expires_at")) != "VALID":
            return None

        return item

    return None


def register_asset(hostname, authorization_reference, expires_at=None):
    if not isinstance(hostname, str) or not hostname.strip():
        raise ValueError("A valid hostname is required.")

    if not isinstance(authorization_reference, str) or not authorization_reference.strip():
        raise ValueError("An authorization reference is required.")

    if expires_at is not None and authorization_expiry_status(expires_at) != "VALID":
        raise ValueError("Authorization expiry must be a valid future timezone-aware timestamp.")

    data = read_json(ASSETS, {"assets": []})

    if not isinstance(data, dict):
        data = {"assets": []}

    entries = data.get("assets", [])
    if not isinstance(entries, list):
        entries = []

    entries = [
        item for item in entries
        if not isinstance(item, dict)
        or item.get("hostname", "").lower() != hostname.lower()
    ]

    item = {
        "hostname": hostname.strip(),
        "authorization_reference": authorization_reference.strip(),
        "expires_at": expires_at,
    }

    entries.append(item)
    data["assets"] = entries

    ASSETS.parent.mkdir(parents=True, exist_ok=True)
    ASSETS.write_text(json.dumps(data, indent=2), encoding="utf-8")

    emit_event("security.asset_registered", {
        "hostname": hostname,
        "expires_at": expires_at,
    })

    return {"status": "SUCCESS", "asset": item}


def passive_dns_lookup(hostname):
    if not isinstance(hostname, str) or not hostname.strip():
        raise ValueError("A valid hostname is required.")

    if _authorized_asset(hostname) is None:
        emit_event("security.passive_dns_denied", {
            "hostname": hostname,
            "reason": "Missing, invalid, or expired authorization",
        })
        return {
            "status": "DENIED",
            "reason": "Missing, invalid, or expired authorization.",
        }

    try:
        results = socket.getaddrinfo(hostname, None)
        addresses = sorted({
            result[4][0] for result in results
        })

        emit_event("security.passive_dns", {
            "hostname": hostname,
            "address_count": len(addresses),
        })

        return {
            "status": "SUCCESS",
            "hostname": hostname,
            "addresses": addresses,
        }

    except OSError as exc:
        return {
            "status": "ERROR",
            "hostname": hostname,
            "message": str(exc),
        }
