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
    if not 1 <= max_signatures <= 1000:
        raise ValueError("max_signatures must be between 1 and 1000.")

    chain = "solana"
    cursor = event_store.get_cursor(chain, stream)
    head = chain_head(chain)
    finalized_slot = head["height"]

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
            raise Web3ProviderError("Solana provider returned duplicate signatures.")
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
            "event_id": signature,
            "block_height": slot,
            "payload": {
                "signature": signature,
                "address": address,
                "failed": item.get("err") is not None,
                "block_time": block_time,
                "confirmation_status": "finalized",
            },
        })

    # The cursor is a finalized-slot high-water mark. We deliberately
    # re-read the bounded recent signature window on each poll so that
    # multiple transactions in the same slot are not skipped.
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
