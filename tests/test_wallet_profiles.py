import pytest

from integrations.web3 import event_store
from integrations.trading_intelligence import wallet_profiles


@pytest.fixture
def isolated_wallet_db(tmp_path, monkeypatch):
    monkeypatch.setattr(
        event_store, "DB_PATH", tmp_path / "wallet_profiles_test.db"
    )
    event_store.initialize_wallet_intelligence()
    return event_store


def test_evm_profile_counts_transfers_and_incomplete_metadata(
    isolated_wallet_db,
):
    store = isolated_wallet_db
    wallet = "0x" + "1" * 40
    contract = "0x" + "2" * 40

    store.record_wallet_transfer("ethereum", {
        "stream": "wallets",
        "event_id": "profile:1",
        "tx_hash": "0x" + "a" * 64,
        "log_index": 0,
        "wallet": wallet,
        "contract": contract,
        "direction": "INCOMING",
        "amount_raw": 1000,
        "decimals": 6,
        "block_height": 100,
    })
    store.record_wallet_transfer("ethereum", {
        "stream": "wallets",
        "event_id": "profile:2",
        "tx_hash": None,
        "log_index": None,
        "wallet": wallet,
        "contract": contract,
        "direction": "OUTGOING",
        "amount_raw": 250,
        "decimals": 6,
        "block_height": 101,
    })

    result = wallet_profiles.get_wallet_profile("ethereum", wallet)

    assert result["observed_activity_count"] == 2
    assert result["incoming_transfer_count"] == 1
    assert result["outgoing_transfer_count"] == 1
    assert result["complete_transfer_metadata_count"] == 1
    assert result["incomplete_transfer_metadata_count"] == 1
    assert result["transfer_evidence_status"] == "MIXED_EVENT_METADATA"
    assert result["unique_asset_count"] == 1
    assert result["assets"][0]["raw_incoming_total"] == "1000"
    assert result["assets"][0]["raw_outgoing_total"] == "250"


def test_profile_does_not_claim_profitability_or_whale_status(
    isolated_wallet_db,
):
    store = isolated_wallet_db
    wallet = "0x" + "3" * 40

    store.upsert_wallet_profile("base", wallet)

    result = wallet_profiles.get_wallet_profile("base", wallet)

    assert result["performance_assessment"]["win_rate"] is None
    assert result["performance_assessment"]["profitability"] is None
    assert result["performance_assessment"]["status"] == (
        "INSUFFICIENT_SWAP_AND_PRICE_EVIDENCE"
    )
    assert result["whale_assessment"]["classification"] is None
    assert result["whale_assessment"]["status"] == (
        "INSUFFICIENT_USD_VALUATION_EVIDENCE"
    )


def test_solana_profile_uses_exact_wallet_case(isolated_wallet_db):
    store = isolated_wallet_db
    wallet = "abcdefghjkmnpqrstuvwxyzabcdefghj"
    mint = "22222222222222222222222222222222"
    signature = "3" * 64

    assert len(wallet) == 32
    assert event_store._validate_wallet_address("solana", wallet) == wallet
    assert event_store._validate_wallet_address(
        "solana", wallet.upper()
    ) == wallet.upper()

    store.record_wallet_activity("solana", {
        "signature": signature,
        "wallet": wallet,
        "mint": mint,
        "block_height": 500,
        "raw_delta": 123,
        "decimals": 9,
    })

    result = wallet_profiles.get_wallet_profile("solana", wallet)
    differently_cased = wallet_profiles.get_wallet_profile(
        "solana", wallet.upper()
    )

    assert result["balance_observation_count"] == 1
    assert result["balance_evidence_status"] == "BALANCE_CHANGE_OBSERVATION"
    assert result["wallet"] == wallet
    assert result["assets"][0]["asset"] == mint
    assert result["execution_authorized"] is False

    # Solana addresses are case-sensitive.
    assert differently_cased["wallet"] == wallet.upper()
    assert differently_cased["balance_observation_count"] == 0


def test_ranking_keeps_same_address_on_different_chains_separate(
    isolated_wallet_db,
):
    store = isolated_wallet_db
    wallet = "0x" + "4" * 40

    store.upsert_wallet_profile("ethereum", wallet)
    store.upsert_wallet_profile("base", wallet)

    result = wallet_profiles.rank_wallet_profiles(limit=10)

    matches = [
        item for item in result["profiles"]
        if item["wallet"] == wallet
    ]

    assert {item["chain"] for item in matches} == {"ethereum", "base"}
    assert result["ranking_basis"] == "OBSERVED_ACTIVITY_ONLY"


def test_profile_rejects_invalid_history_limit(isolated_wallet_db):
    wallet = "0x" + "5" * 40

    with pytest.raises(ValueError):
        wallet_profiles.get_wallet_profile(
            "ethereum", wallet, history_limit=True
        )

    with pytest.raises(ValueError):
        wallet_profiles.rank_wallet_profiles(limit=101)






def test_ranking_scans_and_includes_profiles_beyond_first_page(
    isolated_wallet_db,
):
    store = isolated_wallet_db
    wallets = ["0x" + f"{index:040x}" for index in range(1, 502)]

    for wallet in wallets:
        store.upsert_wallet_profile("ethereum", wallet)

    # Give the final wallet observed transfer activity so it should rank
    # ahead of the inactive profiles.
    store.record_wallet_transfer("ethereum", {
        "stream": "pagination-test",
        "event_id": "page:activity",
        "tx_hash": "0x" + "a" * 64,
        "log_index": 0,
        "wallet": wallets[-1],
        "contract": "0x" + "f" * 40,
        "direction": "INCOMING",
        "amount_raw": 100,
        "decimals": 18,
        "block_height": 100,
    })

    first_page = store.list_wallet_profiles(
        "ethereum", limit=500, offset=0
    )
    second_page = store.list_wallet_profiles(
        "ethereum", limit=500, offset=500
    )

    assert len(first_page) == 500
    assert len(second_page) == 1

    first_wallets = {item["wallet"] for item in first_page}
    second_wallets = {item["wallet"] for item in second_page}

    assert first_wallets.isdisjoint(second_wallets)
    assert first_wallets | second_wallets == set(wallets)

    ranking = wallet_profiles.rank_wallet_profiles(
        chain="ethereum", limit=100
    )

    assert ranking["catalogue_profiles_scanned"] == 501
    assert ranking["count"] == 100
    assert any(
        item["wallet"] == wallets[-1]
        for item in ranking["profiles"]
    )
