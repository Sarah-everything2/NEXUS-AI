"""Solana address and transaction-readiness validation. No signing or submission."""
from solders.pubkey import Pubkey

def validate_solana_address(address):
    try:
        key = Pubkey.from_string(str(address).strip())
        return {"status": "VALID", "address": str(key)}
    except Exception:
        return {"status": "INVALID", "reason": "Invalid Solana public key."}

def validate_solana_transfer(source, destination, lamports):
    src = validate_solana_address(source)
    dst = validate_solana_address(destination)
    if src["status"] != "VALID" or dst["status"] != "VALID":
        return {"status": "BLOCKED", "reason": "Invalid source or destination."}
    try:
        amount = int(lamports)
    except (ValueError, TypeError):
        return {"status": "BLOCKED", "reason": "Amount must be an integer."}
    if amount <= 0:
        return {"status": "BLOCKED", "reason": "Amount must be positive."}
    return {
        "status": "VALIDATION_ONLY",
        "source": src["address"],
        "destination": dst["address"],
        "lamports": amount,
        "signing": False,
        "submission": False
    }
