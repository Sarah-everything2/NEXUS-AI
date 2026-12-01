import pytest

from integrations.web3 import event_store
from integrations.trading_intelligence.wallet_intelligence import analyze_wallet_event
from integrations.trading_intelligence.pipeline import (
    analyze_chain_events,
    ERC20_TRANSFER_TOPIC,
)


WATCHED = "0x1111111111111111111111111111111111111111"
OTHER = "0x2222222222222222222222222222222222222222"
TOKEN = "0x3333333333333333333333333333333333333333"


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(
        event_store, "DB_PATH", tmp_path / "test_nexus.db"
    )


def _word(address):
    return "0x" + address[2:].rjust(64, "0")


def _transfer_payload(sender=WATCHED, recipient=OTHER):
    return {
        "address": TOKEN,
        "transaction_hash": "0x" + "a" * 64,
        "log_index": 0,
        "topics": [
            ERC20_TRANSFER_TOPIC,
            _word(sender),
            _word(recipient),
        ],
        "data": "0x" + format(12345, "064x"),
    }


def test_decodes_transfer_and_matches_watched_wallet(isolated_store):
    event_store.commit_batch(
        "ethereum",
        "test_stream",
        [{
            "event_id": "tx1:0",
            "block_height": 100,
            "payload": _transfer_payload(),
        }],
        100,
    )

    result = analyze_chain_events(
        "ethereum", "test_stream", [WATCHED]
    )

    assert result["events_analyzed"] == 1
    assert result["decoded_transfers"] == 1
    assert result["watched_wallet_matches"] == 1

    event = result["events"][0]
    assert event["event_type"] == "erc20_transfer"
    assert event["side"] == "transfer"
    assert event["trade_direction_verified"] is False
    assert event["amount_usd"] is None
    assert event["wallet_analyses"][0]["candidate"] is False
    assert result["execution"] is False


def test_transfer_is_not_misclassified_as_buy(isolated_store):
    event_store.commit_batch(
        "bnb",
        "test_stream",
        [{
            "event_id": "tx2:0",
            "block_height": 200,
            "payload": _transfer_payload(),
        }],
        200,
    )

    result = analyze_chain_events("bnb", "test_stream", [WATCHED])

    event = result["events"][0]
    assert event["side"] == "transfer"
    assert event["trade_direction_verified"] is False
    assert all(
        item["candidate"] is False
        for item in event["wallet_analyses"]
    )


def test_unknown_evm_log_remains_opaque(isolated_store):
    event_store.commit_batch(
        "base",
        "test_stream",
        [{
            "event_id": "tx3:0",
            "block_height": 300,
            "payload": {
                "address": TOKEN,
                "topics": ["0x" + "f" * 64],
                "data": "0x",
            },
        }],
        300,
    )

    result = analyze_chain_events("base", "test_stream", [WATCHED])

    assert result["opaque_events"] == 1
    assert result["events"][0]["event_type"] == "opaque"
    assert result["events"][0]["wallet_analyses"] == []


def test_solana_signature_is_not_treated_as_decoded_trade(isolated_store):
    event_store.commit_batch(
        "solana",
        "test_stream",
        [{
            "event_id": "wallet1:signature1",
            "block_height": 400,
            "payload": {
                "address": WATCHED,
                "signature": "signature1",
                "failed": False,
            },
        }],
        400,
    )

    result = analyze_chain_events("solana", "test_stream", [WATCHED])

    event = result["events"][0]
    assert event["status"] == "SOLANA_TRANSACTION_DETAILS_REQUIRED"
    assert event["event_type"] == "opaque"
    assert event["trade_instruction"] is False


def test_invalid_watchlist_is_rejected():
    with pytest.raises(ValueError):
        analyze_chain_events("ethereum", "test_stream", ["", WATCHED])


def test_invalid_limit_is_rejected():
    with pytest.raises(ValueError):
        analyze_chain_events("ethereum", "test_stream", [WATCHED], limit=501)


def test_shared_wallet_matcher_preserves_solana_case():
    address = "AbCdEf123456789"
    event = {"wallet": address, "side": "transfer"}

    assert analyze_wallet_event(
        event, [address], chain="solana"
    )["watchlist_match"] is True

    assert analyze_wallet_event(
        event, [address.lower()], chain="solana"
    )["watchlist_match"] is False


def test_shared_wallet_matcher_keeps_evm_case_insensitive():
    address = "0x" + "a" * 40
    event = {"wallet": address, "side": "transfer"}

    assert analyze_wallet_event(
        event, [address.upper()], chain="ethereum"
    )["watchlist_match"] is True



def test_watched_evm_transfers_are_persisted_by_direction(isolated_store):
    from integrations.web3.event_store import list_wallet_transfers

    payload = _transfer_payload(sender=WATCHED, recipient=OTHER)
    event_store.commit_batch(
        "ethereum",
        "transfer_history",
        [{
            "event_id": "historytx:0",
            "block_height": 501,
            "payload": payload,
        }],
        501,
    )

    result = analyze_chain_events(
        "ethereum", "transfer_history", [WATCHED, OTHER]
    )

    assert result["watched_wallet_matches"] == 2
    directions = {
        item["wallet"]: item["transfer_direction"]
        for item in result["events"][0]["wallet_analyses"]
    }
    assert directions[WATCHED] == "OUTGOING"
    assert directions[OTHER] == "INCOMING"

    outgoing = list_wallet_transfers("ethereum", WATCHED)
    incoming = list_wallet_transfers("ethereum", OTHER)

    assert len(outgoing) == 1
    assert outgoing[0]["direction"] == "OUTGOING"
    assert outgoing[0]["amount_raw"] == 12345
    assert outgoing[0]["tx_hash"] == "0x" + "a" * 64
    assert outgoing[0]["log_index"] == 0

    assert len(incoming) == 1
    assert incoming[0]["direction"] == "INCOMING"


def test_evm_transfer_persistence_is_idempotent(isolated_store):
    from integrations.web3.event_store import list_wallet_transfers

    event = {
        "stream": "dedupe_stream",
        "event_id": "dedupe:0",
        "tx_hash": "0x" + "b" * 64,
        "log_index": 0,
        "wallet": WATCHED,
        "contract": TOKEN,
        "direction": "OUTGOING",
        "amount_raw": 50,
        "decimals": None,
        "block_height": 600,
    }

    first = event_store.record_wallet_transfer("base", event)
    second = event_store.record_wallet_transfer("base", event)

    assert first["status"] == "SAVED"
    assert second["status"] == "DUPLICATE"
    assert len(list_wallet_transfers("base", WATCHED)) == 1


def test_evm_transfer_store_rejects_invalid_direction(isolated_store):
    event = {
        "stream": "invalid_stream",
        "event_id": "invalid:0",
        "wallet": WATCHED,
        "contract": TOKEN,
        "direction": "BUY",
        "amount_raw": 50,
        "block_height": 600,
    }

    with pytest.raises(ValueError):
        event_store.record_wallet_transfer("ethereum", event)


def test_evm_transfer_store_rejects_solana_chain(isolated_store):
    with pytest.raises(ValueError):
        event_store.record_wallet_transfer("solana", {})
