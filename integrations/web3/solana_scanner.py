"""Bounded, read-only Solana finalized-signature scanner."""
import re

from integrations.web3.client import (
    CHAINS, _bounded_request, Web3ProviderError
)
from integrations.web3.events import chain_head
from integrations.web3 import event_store

ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
SIGNATURE_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{64,88}$")


def scan_solana_events(address, stream, *, max_signatures=100):
    if not isinstance(address, str) or not ADDRESS_RE.fullmatch(address):
        raise ValueError("A valid Solana address is required.")

    if isinstance(max_signatures, bool) or not isinstance(max_signatures, int):
        raise ValueError("max_signatures must be an integer.")

    if not 1 <= max_signatures <= event_store.MAX_BATCH:
        raise ValueError(
            f"max_signatures must be between 1 and {event_store.MAX_BATCH}."
        )

    chain = "solana"
    cursor = event_store.get_cursor(chain, stream)
    head = chain_head(chain)

    if not isinstance(head, dict):
        raise Web3ProviderError("Solana chain head response is invalid.")

    finalized_slot = head.get("height")
    if (
        isinstance(finalized_slot, bool)
        or not isinstance(finalized_slot, int)
        or finalized_slot < 0
    ):
        raise Web3ProviderError("Solana finalized slot is invalid.")

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getSignaturesForAddress",
        "params": [
            address,
            {
                "limit": max_signatures,
                "commitment": "finalized",
            },
        ],
    }

    response = _bounded_request(
        "POST", CHAINS[chain]["rpc"], json_body=payload
    )

    if (
        not isinstance(response, dict)
        or response.get("id") != 1
        or response.get("error")
    ):
        raise Web3ProviderError(
            "Solana signature provider returned an invalid response."
        )

    signatures = response.get("result")
    if not isinstance(signatures, list) or len(signatures) > max_signatures:
        raise Web3ProviderError(
            "Solana signature response exceeded its limit."
        )

    events = []
    seen = set()

    for item in signatures:
        if not isinstance(item, dict):
            raise Web3ProviderError("Solana signature entry is invalid.")

        signature = item.get("signature")
        slot = item.get("slot")
        block_time = item.get("blockTime")
        confirmation = item.get("confirmationStatus")

        if not isinstance(signature, str) or not SIGNATURE_RE.fullmatch(signature):
            raise Web3ProviderError("Solana transaction signature is invalid.")

        if signature in seen:
            raise Web3ProviderError(
                "Solana provider returned duplicate signatures."
            )
        seen.add(signature)

        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
            raise Web3ProviderError("Solana signature slot is invalid.")

        if slot > finalized_slot:
            raise Web3ProviderError(
                "Solana signature exceeds the finalized slot."
            )

        if block_time is not None and (
            isinstance(block_time, bool)
            or not isinstance(block_time, int)
            or block_time < 0
        ):
            raise Web3ProviderError("Solana block time is invalid.")

        if confirmation not in (None, "finalized"):
            raise Web3ProviderError(
                "Solana returned a non-finalized signature."
            )

        events.append({
            # One transaction may involve several watched addresses.
            # Scope the event ID so each address gets its own record.
            "event_id": f"{address}:{signature}",
            "block_height": slot,
            "payload": {
                "signature": signature,
                "address": address,
                "failed": item.get("err") is not None,
                "block_time": block_time,
                "confirmation_status": "finalized",
            },
        })

    # This is a finalized-slot high-water mark, not a pagination cursor.
    # Re-reading the recent page makes polling idempotent, but a full page
    # can still indicate older signatures that have not been collected.
    committed = event_store.commit_batch(
        chain, stream, events, finalized_slot
    )

    page_full = len(signatures) == max_signatures

    return {
        "status": "PAGE_LIMIT_REACHED" if page_full else "SCANNED",
        "chain": chain,
        "address": address,
        "previous_cursor": cursor,
        "finalized_slot": finalized_slot,
        "signatures_received": len(signatures),
        "events_inserted": committed["inserted"],
        "duplicates": committed["duplicates"],
        "cursor": committed["cursor"],
        "possible_older_events": page_full,
        "read_only": True,
        "transactions_submitted": False,
        "coverage_note": (
            "The page is full; older signatures may remain outside this "
            "bounded recent window."
            if page_full else
            "The returned recent signature page was not full; this is "
            "not a historical completeness guarantee."
        ),
    }

def _token_balance_map(entries):
    """Validate and aggregate Solana pre/post SPL token balance entries."""
    if not isinstance(entries, list) or len(entries) > 500:
        raise Web3ProviderError("Solana token balance data is invalid.")

    balances = {}
    for item in entries:
        if not isinstance(item, dict):
            raise Web3ProviderError("Solana token balance entry is invalid.")

        account_index = item.get("accountIndex")
        mint = item.get("mint")
        owner = item.get("owner")
        token_amount = item.get("uiTokenAmount")

        if (
            isinstance(account_index, bool)
            or not isinstance(account_index, int)
            or account_index < 0
            or not isinstance(mint, str)
            or not ADDRESS_RE.fullmatch(mint)
            or (owner is not None and (
                not isinstance(owner, str) or not ADDRESS_RE.fullmatch(owner)
            ))
            or not isinstance(token_amount, dict)
        ):
            raise Web3ProviderError("Solana token balance fields are invalid.")

        raw_amount = token_amount.get("amount")
        decimals = token_amount.get("decimals")

        if (
            not isinstance(raw_amount, str)
            or not raw_amount.isdigit()
            or len(raw_amount) > 78
            or isinstance(decimals, bool)
            or not isinstance(decimals, int)
            or not 0 <= decimals <= 30
        ):
            raise Web3ProviderError("Solana token amount is invalid.")

        key = (account_index, mint, owner)
        if key in balances:
            raise Web3ProviderError("Duplicate Solana token balance entry.")

        balances[key] = {
            "amount": int(raw_amount),
            "decimals": decimals,
        }

    return balances


def decode_solana_transaction(signature, transaction_result):
    """Decode verified transaction metadata; never infer a trade direction."""
    if not isinstance(signature, str) or not SIGNATURE_RE.fullmatch(signature):
        raise ValueError("A valid Solana transaction signature is required.")

    if not isinstance(transaction_result, dict):
        raise Web3ProviderError("Solana transaction result is invalid.")

    slot = transaction_result.get("slot")
    block_time = transaction_result.get("blockTime")
    meta = transaction_result.get("meta")
    transaction = transaction_result.get("transaction")

    if (
        isinstance(slot, bool)
        or not isinstance(slot, int)
        or slot < 0
        or (block_time is not None and (
            isinstance(block_time, bool)
            or not isinstance(block_time, int)
            or block_time < 0
        ))
        or not isinstance(meta, dict)
        or not isinstance(transaction, dict)
    ):
        raise Web3ProviderError("Solana transaction metadata is invalid.")

    fee = meta.get("fee")
    if isinstance(fee, bool) or not isinstance(fee, int) or fee < 0:
        raise Web3ProviderError("Solana transaction fee is invalid.")

    pre = _token_balance_map(meta.get("preTokenBalances", []))
    post = _token_balance_map(meta.get("postTokenBalances", []))

    changes = {}
    for key in set(pre) | set(post):
        before = pre.get(key, {"amount": 0, "decimals": post.get(key, {}).get("decimals", 0)})
        after = post.get(key, {"amount": 0, "decimals": before["decimals"]})

        if before["decimals"] != after["decimals"]:
            raise Web3ProviderError("Solana token decimals changed within a transaction.")

        delta = after["amount"] - before["amount"]
        if delta == 0:
            continue

        account_index, mint, owner = key
        aggregate_key = (owner, mint)
        entry = changes.setdefault(aggregate_key, {
            "owner": owner,
            "mint": mint,
            "raw_delta": 0,
            "decimals": before["decimals"],
            "account_indexes": [],
        })
        entry["raw_delta"] += delta
        entry["account_indexes"].append(account_index)

    token_changes = []
    for entry in changes.values():
        entry["account_indexes"] = sorted(set(entry["account_indexes"]))
        token_changes.append(entry)

    distinct_changed_mints = {
        item["mint"] for item in token_changes if item["raw_delta"] != 0
    }

    failed = meta.get("err") is not None

    return {
        "chain": "solana",
        "signature": signature,
        "slot": slot,
        "block_time": block_time,
        "status": "FAILED" if failed else "SUCCESS",
        "fee_lamports": fee,
        "token_balance_changes": token_changes,
        "possible_swap_pattern": (
            not failed and len(distinct_changed_mints) >= 2
        ),
        "trade_direction": "unknown",
        "trade_direction_verified": False,
        "read_only": True,
        "transactions_submitted": False,
        "warning": (
            "Token balance changes are not proof of a swap. "
            "Instruction and market-context analysis is required."
        ),
    }


def get_solana_transaction(signature):
    """Fetch one finalized Solana transaction using the fixed RPC endpoint."""
    if not isinstance(signature, str) or not SIGNATURE_RE.fullmatch(signature):
        raise ValueError("A valid Solana transaction signature is required.")

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "getTransaction",
        "params": [
            signature,
            {
                "commitment": "finalized",
                "encoding": "jsonParsed",
                "maxSupportedTransactionVersion": 0,
            },
        ],
    }

    response = _bounded_request(
        "POST", CHAINS["solana"]["rpc"], json_body=payload
    )

    if (
        not isinstance(response, dict)
        or response.get("id") != 1
        or response.get("error")
    ):
        raise Web3ProviderError(
            "Solana transaction provider returned an invalid response."
        )

    result = response.get("result")
    if result is None:
        return {
            "status": "TRANSACTION_UNAVAILABLE",
            "signature": signature,
            "read_only": True,
            "transactions_submitted": False,
        }

    return decode_solana_transaction(signature, result)
