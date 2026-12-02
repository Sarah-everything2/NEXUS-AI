"""EVM transaction validation and simulation bridge."""
from web3 import Web3
from integrations.external_hub import emit_event

ALLOWED_CHAINS = {1, 56, 8453, 137, 42161, 10}

def validate_transaction(chain_id, sender, to, value_wei=0, data="0x"):
    if int(chain_id) not in ALLOWED_CHAINS:
        return {"status": "BLOCKED", "reason": "Chain is not allowlisted."}
    if not Web3.is_address(sender) or not Web3.is_address(to):
        return {"status": "BLOCKED", "reason": "Invalid EVM address."}
    if int(value_wei) < 0:
        return {"status": "BLOCKED", "reason": "Negative value rejected."}
    if not isinstance(data, str) or not data.startswith("0x"):
        return {"status": "BLOCKED", "reason": "Transaction data must be hex-prefixed."}
    return {
        "status": "VALIDATION_ONLY",
        "chain_id": int(chain_id),
        "from": Web3.to_checksum_address(sender),
        "to": Web3.to_checksum_address(to),
        "value": int(value_wei),
        "data": data
    }

def simulate_transaction(rpc_url, transaction):
    if not rpc_url.startswith("https://"):
        return {"status": "BLOCKED", "reason": "HTTPS RPC required."}
    if transaction.get("status") != "VALIDATION_ONLY":
        return {"status": "BLOCKED", "reason": "Validate transaction first."}
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 10}))
    try:
        if not w3.is_connected():
            return {"status": "ERROR", "reason": "RPC unavailable."}
        if w3.eth.chain_id != transaction["chain_id"]:
            return {"status": "BLOCKED", "reason": "RPC chain ID mismatch."}
        tx = {k: transaction[k] for k in ("from", "to", "value", "data")}
        estimate = w3.eth.estimate_gas(tx)
        result = {"status": "SIMULATED", "estimated_gas": estimate}
        emit_event("web3.transaction_simulated", {
            "chain_id": transaction["chain_id"], "to": transaction["to"],
            "estimated_gas": estimate
        })
        return result
    except Exception as exc:
        return {"status": "SIMULATION_FAILED", "reason": str(exc)[:300]}
