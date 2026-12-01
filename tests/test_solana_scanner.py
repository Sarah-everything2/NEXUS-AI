import pytest

from integrations.web3 import event_store
from integrations.web3 import solana_scanner as scanner


ADDRESS_A = "B" * 32
ADDRESS_B = "C" * 32
SIGNATURE = "A" * 64


@pytest.fixture
def isolated_scanner_db(tmp_path, monkeypatch):
    monkeypatch.setattr(
        event_store, "DB_PATH", tmp_path / "web3_test.db"
    )
    monkeypatch.setattr(
        scanner, "chain_head",
        lambda chain: {"height": 1000}
    )
    monkeypatch.setattr(
        scanner, "_bounded_request",
        lambda *args, **kwargs: {
            "jsonrpc": "2.0",
            "id": 1,
            "result": [{
                "signature": SIGNATURE,
                "slot": 999,
                "blockTime": 123,
                "confirmationStatus": "finalized",
                "err": None,
            }],
        }
    )


def test_same_signature_is_stored_for_two_addresses(isolated_scanner_db):
    first = scanner.scan_solana_events(ADDRESS_A, "wallet_watch")
    second = scanner.scan_solana_events(ADDRESS_B, "wallet_watch")

    assert first["events_inserted"] == 1
    assert second["events_inserted"] == 1

    records = event_store.list_events(
        "solana", "wallet_watch", limit=10
    )
    ids = {record["event_id"] for record in records}

    assert f"{ADDRESS_A}:{SIGNATURE}" in ids
    assert f"{ADDRESS_B}:{SIGNATURE}" in ids
    assert len(records) == 2


def test_scanner_rejects_batch_limit_above_store_limit(
    isolated_scanner_db, monkeypatch
):
    def unexpected_call(*args, **kwargs):
        pytest.fail("Provider must not be called for an invalid batch limit.")

    monkeypatch.setattr(scanner, "chain_head", unexpected_call)

    with pytest.raises(ValueError, match="max_signatures"):
        scanner.scan_solana_events(
            ADDRESS_A,
            "wallet_watch",
            max_signatures=event_store.MAX_BATCH + 1,
        )


def test_invalid_provider_response_does_not_advance_cursor(
    isolated_scanner_db, monkeypatch
):
    monkeypatch.setattr(
        scanner, "_bounded_request",
        lambda *args, **kwargs: {
            "jsonrpc": "2.0",
            "id": 999,
            "result": [],
        }
    )

    with pytest.raises(scanner.Web3ProviderError):
        scanner.scan_solana_events(ADDRESS_A, "wallet_watch")

    assert event_store.get_cursor("solana", "wallet_watch") is None
    assert event_store.list_events("solana", "wallet_watch") == []


def test_full_page_reports_possible_older_events(
    isolated_scanner_db, monkeypatch
):
    monkeypatch.setattr(
        scanner, "_bounded_request",
        lambda *args, **kwargs: {
            "jsonrpc": "2.0",
            "id": 1,
            "result": [{
                "signature": SIGNATURE,
                "slot": 999,
                "blockTime": 123,
                "confirmationStatus": "finalized",
                "err": None,
            }],
        }
    )

    result = scanner.scan_solana_events(
        ADDRESS_A, "wallet_watch", max_signatures=1
    )

    assert result["status"] == "PAGE_LIMIT_REACHED"
    assert result["possible_older_events"] is True
    assert result["read_only"] is True
    assert result["transactions_submitted"] is False
