import pytest

from integrations.trading_intelligence import pipeline
from integrations.web3 import event_store


SIGNATURE = "A" * 64
OWNER = "B" * 32
MINT = "C" * 32


@pytest.fixture
def isolated_wallet_store(tmp_path, monkeypatch):
    monkeypatch.setattr(
        event_store, "DB_PATH", tmp_path / "wallet_test.db"
    )
    event_store.initialize()


def test_solana_wallet_activity_matches_verified_owner(
    monkeypatch, isolated_wallet_store
):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [{
            "event_id": "wallet:" + SIGNATURE,
            "payload": {"signature": SIGNATURE},
        }],
    )

    monkeypatch.setattr(
        "integrations.web3.solana_scanner.get_solana_transaction",
        lambda signature: {
            "status": "SUCCESS",
            "slot": 100,
            "block_time": 123456,
            "fee_lamports": 5000,
            "possible_swap_pattern": False,
            "token_balance_changes": [{
                "owner": OWNER,
                "mint": MINT,
                "raw_delta": 150,
                "decimals": 6,
            }],
        },
    )

    result = pipeline.analyze_solana_wallet_events([OWNER])

    assert result["events_analyzed"] == 1
    assert result["wallet_activity_matches"] == 1

    activity = result["events"][0]["wallet_activity"][0]
    assert activity["activity"] == "TOKEN_BALANCE_INCREASE"
    assert activity["persistence_status"] == "SAVED"
    assert activity["side"] == "unknown"
    assert activity["candidate_for_copy_trade"] is False

    history = event_store.list_wallet_activity("solana", OWNER)
    assert len(history) == 1
    assert history[0]["raw_delta"] == 150
    assert result["transactions_submitted"] is False


def test_solana_wallet_activity_does_not_attribute_unknown_owner(
    monkeypatch, isolated_wallet_store
):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [{
            "event_id": "wallet:" + SIGNATURE,
            "payload": {"signature": SIGNATURE},
        }],
    )

    monkeypatch.setattr(
        "integrations.web3.solana_scanner.get_solana_transaction",
        lambda signature: {
            "status": "SUCCESS",
            "slot": 100,
            "block_time": 123456,
            "fee_lamports": 5000,
            "possible_swap_pattern": False,
            "token_balance_changes": [{
                "owner": None,
                "mint": MINT,
                "raw_delta": 150,
                "decimals": 6,
            }],
        },
    )

    result = pipeline.analyze_solana_wallet_events([OWNER])

    assert result["wallet_activity_matches"] == 0
    assert result["events"][0]["wallet_activity"] == []


def test_solana_wallet_activity_validates_limit():
    with pytest.raises(ValueError):
        pipeline.analyze_solana_wallet_events([], limit=101)


def test_solana_wallet_activity_is_read_only(monkeypatch):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [],
    )

    result = pipeline.analyze_solana_wallet_events([])

    assert result["read_only"] is True
    assert result["execution"] is False
    assert result["trade_instruction"] is False
    assert result["transactions_submitted"] is False


def test_failed_solana_transaction_is_not_persisted(
    monkeypatch, isolated_wallet_store
):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [{
            "event_id": "wallet:" + SIGNATURE,
            "payload": {"signature": SIGNATURE},
        }],
    )

    monkeypatch.setattr(
        "integrations.web3.solana_scanner.get_solana_transaction",
        lambda signature: {
            "status": "FAILED",
            "slot": 100,
            "block_time": 123456,
            "fee_lamports": 5000,
            "possible_swap_pattern": False,
            "token_balance_changes": [{
                "owner": OWNER,
                "mint": MINT,
                "raw_delta": 150,
                "decimals": 6,
            }],
        },
    )

    result = pipeline.analyze_solana_wallet_events([OWNER])

    assert result["wallet_activity_matches"] == 0
    assert event_store.list_wallet_activity("solana", OWNER) == []

def test_solana_wallet_matching_is_case_sensitive(
    monkeypatch, isolated_wallet_store
):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [{
            "event_id": "wallet:" + SIGNATURE,
            "payload": {"signature": SIGNATURE},
        }],
    )

    monkeypatch.setattr(
        "integrations.web3.solana_scanner.get_solana_transaction",
        lambda signature: {
            "status": "SUCCESS",
            "slot": 100,
            "block_time": 123456,
            "fee_lamports": 5000,
            "possible_swap_pattern": False,
            "token_balance_changes": [{
                "owner": OWNER,
                "mint": MINT,
                "raw_delta": 150,
                "decimals": 6,
            }],
        },
    )

    # Solana Base58 addresses are case-sensitive.
    result = pipeline.analyze_solana_wallet_events([OWNER.lower()])

    assert result["wallet_activity_matches"] == 0
    assert result["events"][0]["wallet_activity"] == []
    assert event_store.list_wallet_activity("solana", OWNER) == []

def test_solana_wallet_matching_is_case_sensitive(
    monkeypatch, isolated_wallet_store
):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [{
            "event_id": "wallet:" + SIGNATURE,
            "payload": {"signature": SIGNATURE},
        }],
    )

    monkeypatch.setattr(
        "integrations.web3.solana_scanner.get_solana_transaction",
        lambda signature: {
            "status": "SUCCESS",
            "slot": 100,
            "block_time": 123456,
            "fee_lamports": 5000,
            "possible_swap_pattern": False,
            "token_balance_changes": [{
                "owner": OWNER,
                "mint": MINT,
                "raw_delta": 150,
                "decimals": 6,
            }],
        },
    )

    # Solana Base58 addresses are case-sensitive.
    result = pipeline.analyze_solana_wallet_events([OWNER.lower()])

    assert result["wallet_activity_matches"] == 0
    assert result["events"][0]["wallet_activity"] == []
    assert event_store.list_wallet_activity("solana", OWNER) == []
