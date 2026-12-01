import pytest

from integrations.web3 import event_store


@pytest.fixture
def wallet_db(tmp_path, monkeypatch):
    monkeypatch.setattr(
        event_store,
        "DB_PATH",
        tmp_path / "wallet_test.db",
    )
    event_store.initialize()
    return event_store


def test_wallet_profile_persists(wallet_db):
    wallet = "B" * 32

    result = wallet_db.upsert_wallet_profile(
        "solana",
        wallet,
        label="Whale candidate",
        source="research",
        tags=["whale", "watch"],
        watchlisted=True,
    )

    assert result["status"] == "SAVED"

    profiles = wallet_db.list_wallet_profiles(
        "solana",
        watchlisted_only=True,
    )

    assert len(profiles) == 1
    assert profiles[0]["wallet"] == wallet
    assert profiles[0]["label"] == "Whale candidate"
    assert profiles[0]["tags"] == ["watch", "whale"]


def test_wallet_activity_is_deduplicated(wallet_db):
    event = {
        "wallet": "B" * 32,
        "signature": "A" * 64,
        "mint": "C" * 32,
        "block_height": 500,
        "raw_delta": 150,
        "decimals": 6,
    }

    first = wallet_db.record_wallet_activity("solana", event)
    second = wallet_db.record_wallet_activity("solana", event)

    assert first["status"] == "SAVED"
    assert second["status"] == "DUPLICATE"

    history = wallet_db.list_wallet_activity(
        "solana",
        event["wallet"],
    )

    assert len(history) == 1
    assert history[0]["raw_delta"] == 150
    assert history[0]["activity"] == "TOKEN_BALANCE_INCREASE"


def test_wallet_activity_records_decreases(wallet_db):
    event = {
        "wallet": "B" * 32,
        "signature": "D" * 64,
        "mint": "C" * 32,
        "block_height": 501,
        "raw_delta": -250,
        "decimals": 6,
    }

    wallet_db.record_wallet_activity("solana", event)

    history = wallet_db.list_wallet_activity(
        "solana",
        event["wallet"],
    )

    assert history[0]["activity"] == "TOKEN_BALANCE_DECREASE"
    assert history[0]["raw_delta"] == -250


def test_wallet_profile_rejects_invalid_address(wallet_db):
    with pytest.raises(ValueError):
        wallet_db.upsert_wallet_profile("solana", "invalid")


def test_wallet_activity_rejects_invalid_signature(wallet_db):
    with pytest.raises(ValueError):
        wallet_db.record_wallet_activity(
            "solana",
            {
                "wallet": "B" * 32,
                "signature": "invalid",
                "mint": "C" * 32,
                "block_height": 10,
                "raw_delta": 100,
                "decimals": 6,
            },
        )


def test_wallet_profile_updates_existing_record(wallet_db):
    wallet = "B" * 32

    wallet_db.upsert_wallet_profile(
        "solana", wallet, label="First", watchlisted=False
    )
    wallet_db.upsert_wallet_profile(
        "solana", wallet, label="Updated", watchlisted=True
    )

    profiles = wallet_db.list_wallet_profiles("solana")

    assert len(profiles) == 1
    assert profiles[0]["label"] == "Updated"
    assert profiles[0]["watchlisted"] is True


def test_wallet_storage_rejects_invalid_delta(wallet_db):
    with pytest.raises(ValueError):
        wallet_db.record_wallet_activity(
            "solana",
            {
                "wallet": "B" * 32,
                "signature": "A" * 64,
                "mint": "C" * 32,
                "block_height": 10,
                "raw_delta": True,
                "decimals": 6,
            },
        )



@pytest.mark.parametrize("offset", [-1, True, 1.5, "1"])
def test_wallet_profile_pagination_rejects_invalid_offset(
    wallet_db, offset
):
    with pytest.raises(ValueError):
        wallet_db.list_wallet_profiles(offset=offset)
