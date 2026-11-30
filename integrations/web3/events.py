"""Bounded read-only chain-head monitoring."""
import re
from integrations.web3.client import CHAINS, _bounded_request, Web3ProviderError

def chain_head(chain):
    if not isinstance(chain, str) or chain.lower() not in CHAINS:
        raise ValueError("Unsupported chain.")
    chain = chain.lower()
    config = CHAINS[chain]

    if config["kind"] == "solana":
        method = "getSlot"
        params = [{"commitment": "finalized"}]
    else:
        method = "eth_blockNumber"
        params = []

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params,
    }
    result = _bounded_request("POST", config["rpc"], json_body=payload)

    if not isinstance(result, dict) or result.get("id") != 1 or result.get("error"):
        raise Web3ProviderError("Chain head response was invalid.")

    value = result.get("result")
    if chain == "solana":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise Web3ProviderError("Solana returned an invalid slot.")
        height = value
    else:
        if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", value):
            raise Web3ProviderError("EVM chain returned an invalid block number.")
        height = int(value, 16)

    return {
        "chain": chain,
        "height_type": "finalized_slot" if chain == "solana" else "latest_block",
        "height": height,
        "rpc_method": method,
        "read_only": True,
        "event_scan": False,
    }
