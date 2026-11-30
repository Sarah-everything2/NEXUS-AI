"""Bounded, read-only EVM log scanner for BNB, Ethereum and Base."""
import re

from integrations.web3.client import (
    CHAINS, _bounded_request, Web3ProviderError
)
from integrations.web3.events import chain_head
from integrations.web3 import event_store

ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
TOPIC_RE = re.compile(r"^0x[a-fA-F0-9]{64}$")
HEX_RE = re.compile(r"^0x(?:[a-fA-F0-9]{2})*$")
HASH_RE = re.compile(r"^0x[a-fA-F0-9]{64}$")


def scan_evm_events(
    chain, stream, addresses, topics, *,
    start_block=None, max_blocks=100,
    confirmations=3, max_logs=200
):
    if chain not in ("bnb", "ethereum", "base"):
        raise ValueError("EVM scanner supports bnb, ethereum and base.")

    if not isinstance(addresses, (list, tuple)) or not 1 <= len(addresses) <= 20:
        raise ValueError("Provide between 1 and 20 contract addresses.")
    if any(not isinstance(a, str) or not ADDRESS_RE.fullmatch(a) for a in addresses):
        raise ValueError("Invalid contract address.")
    addresses = list(dict.fromkeys(a.lower() for a in addresses))

    if not isinstance(topics, (list, tuple)) or not 1 <= len(topics) <= 4:
        raise ValueError("Provide 1 to 4 indexed event topics.")
    if any(not isinstance(t, str) or not TOPIC_RE.fullmatch(t) for t in topics):
        raise ValueError("Each topic must be a 32-byte hex value.")
    topics = [t.lower() for t in topics]

    if isinstance(max_blocks, bool) or not isinstance(max_blocks, int) or not 1 <= max_blocks <= 2000:
        raise ValueError("max_blocks must be between 1 and 2000.")
    if isinstance(confirmations, bool) or not isinstance(confirmations, int) or not 0 <= confirmations <= 10000:
        raise ValueError("Invalid confirmation depth.")
    if isinstance(max_logs, bool) or not isinstance(max_logs, int) or not 1 <= max_logs <= 500:
        raise ValueError("max_logs must be between 1 and 500.")

    cursor = event_store.get_cursor(chain, stream)
    if cursor is None:
        if isinstance(start_block, bool) or not isinstance(start_block, int) or start_block < 0:
            raise ValueError("A non-negative start_block is required for a new stream.")
        from_block = start_block
    else:
        from_block = cursor + 1

    head = chain_head(chain)
    safe_head = head["height"] - confirmations
    if safe_head < from_block:
        return {
            "status": "NO_NEW_BLOCKS",
            "chain": chain,
            "from_block": from_block,
            "safe_head": safe_head,
            "read_only": True,
        }

    to_block = min(safe_head, from_block + max_blocks - 1)

    log_filter = {
        "fromBlock": hex(from_block),
        "toBlock": hex(to_block),
        "address": addresses[0] if len(addresses) == 1 else addresses,
        "topics": topics,
    }
    response = _bounded_request(
        "POST",
        CHAINS[chain]["rpc"],
        json_body={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "eth_getLogs",
            "params": [log_filter],
        },
    )

    if not isinstance(response, dict) or response.get("id") != 1 or response.get("error"):
        raise Web3ProviderError("EVM log provider returned an invalid response.")

    logs = response.get("result")
    if not isinstance(logs, list) or len(logs) > max_logs:
        raise Web3ProviderError("EVM log response exceeded its event limit.")

    events = []
    for item in logs:
        if not isinstance(item, dict):
            raise Web3ProviderError("EVM log entry is invalid.")

        address = item.get("address")
        tx_hash = item.get("transactionHash")
        block_hex = item.get("blockNumber")
        index_hex = item.get("logIndex")
        data = item.get("data")
        event_topics = item.get("topics")

        if not isinstance(address, str) or not ADDRESS_RE.fullmatch(address):
            raise Web3ProviderError("EVM log contract address is invalid.")
        if address.lower() not in addresses:
            raise Web3ProviderError("EVM log contains an unrequested contract.")
        if not isinstance(tx_hash, str) or not HASH_RE.fullmatch(tx_hash):
            raise Web3ProviderError("EVM transaction hash is invalid.")
        if not isinstance(block_hex, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", block_hex):
            raise Web3ProviderError("EVM log block number is invalid.")
        if not isinstance(index_hex, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", index_hex):
            raise Web3ProviderError("EVM log index is invalid.")
        if not isinstance(data, str) or len(data) > 12000 or not HEX_RE.fullmatch(data):
            raise Web3ProviderError("EVM log data is invalid or too large.")
        if not isinstance(event_topics, list) or not 1 <= len(event_topics) <= 4:
            raise Web3ProviderError("EVM log topics are invalid.")
        if any(not isinstance(t, str) or not TOPIC_RE.fullmatch(t) for t in event_topics):
            raise Web3ProviderError("EVM log topic format is invalid.")

        removed = item.get("removed", False)
        if not isinstance(removed, bool) or removed:
            raise Web3ProviderError("EVM log is removed or has an invalid removed flag.")

        if event_topics[0].lower() not in topics:
            raise Web3ProviderError("EVM log does not match the requested event topics.")

        block_height = int(block_hex, 16)
        log_index = int(index_hex, 16)
        if not from_block <= block_height <= to_block:
            raise Web3ProviderError("EVM log is outside the requested block range.")

        events.append({
            "event_id": f"{tx_hash.lower()}:{log_index}",
            "block_height": block_height,
            "payload": {
                "address": address.lower(),
                "transaction_hash": tx_hash.lower(),
                "log_index": log_index,
                "topics": [t.lower() for t in event_topics],
                "data": data.lower(),
            },
        })

    committed = event_store.commit_batch(chain, stream, events, to_block)
    return {
        "status": "SCANNED",
        "chain": chain,
        "from_block": from_block,
        "to_block": to_block,
        "events_received": len(events),
        "events_inserted": committed["inserted"],
        "duplicates": committed["duplicates"],
        "cursor": committed["cursor"],
        "read_only": True,
        "transactions_submitted": False,
    }
