"""Copy-trading observation feed. Never places trades."""
import uuid
from pathlib import Path
from web3 import Web3
from integrations.external_hub import read_json, write_json, emit_event

WATCHLIST = Path(__file__).resolve().parents[2] / "data" / "trading" / "copy_watchlist.json"
EVENTS = Path(__file__).resolve().parents[2] / "data" / "trading" / "copy_events.json"

def register_copy_wallet(address, chain="ethereum", label=""):
    if not Web3.is_address(address):
        return {"status": "INVALID", "reason": "Invalid EVM wallet address."}

    address = Web3.to_checksum_address(address)
    saved = read_json(WATCHLIST, {"wallets": []})

    if any(x["address"].lower() == address.lower() and
           x["chain"] == chain for x in saved["wallets"]):
        return {"status": "EXISTS"}

    item = {
        "id": str(uuid.uuid4()),
        "address": address,
        "chain": str(chain).lower(),
        "label": str(label)[:100],
        "enabled": True
    }

    saved["wallets"].append(item)
    write_json(WATCHLIST, saved)

    emit_event("copy_trading.wallet_registered", {
        "address": address,
        "chain": chain
    })

    return {"status": "SUCCESS", "wallet": item}

def list_copy_wallets():
    saved = read_json(WATCHLIST, {"wallets": []})
    return {"status": "SUCCESS", "wallets": saved["wallets"]}

def record_copy_observation(address, chain, event_type,
                            transaction_hash, details=None):
    saved = read_json(WATCHLIST, {"wallets": []})

    wallet = next((
        x for x in saved["wallets"]
        if x["address"].lower() == str(address).lower()
        and x["chain"] == str(chain).lower()
        and x.get("enabled") is True
    ), None)

    if not wallet:
        return {"status": "BLOCKED", "reason": "Wallet is not on the enabled watchlist."}

    if not transaction_hash or len(str(transaction_hash)) > 200:
        return {"status": "INVALID", "reason": "Transaction reference required."}

    observations = read_json(EVENTS, {"events": []})

    event = {
        "id": str(uuid.uuid4()),
        "wallet_id": wallet["id"],
        "address": wallet["address"],
        "chain": wallet["chain"],
        "event_type": str(event_type)[:80],
        "transaction_hash": str(transaction_hash),
        "details": details if isinstance(details, dict) else {},
        "execution": False
    }

    observations["events"].append(event)
    write_json(EVENTS, observations)

    emit_event("copy_trading.observation", {
        "wallet": wallet["address"],
        "chain": wallet["chain"],
        "transaction_hash": event["transaction_hash"]
    })

    return {"status": "SUCCESS", "event": event}

def list_copy_observations(limit=50):
    saved = read_json(EVENTS, {"events": []})
    try:
        limit = max(1, min(int(limit), 200))
    except (ValueError, TypeError):
        limit = 50

    return {"status": "SUCCESS", "events": saved["events"][-limit:]}
