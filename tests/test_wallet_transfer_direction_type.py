import pytest

from integrations.web3 import event_store


@pytest.mark.parametrize("bad_direction", [[], {}, None, 123])
def test_transfer_rejects_non_string_direction(tmp_path, monkeypatch, bad_direction):
    monkeypatch.setattr(
        event_store, "DB_PATH", tmp_path / "invalid_direction_test.db"
    )

    with pytest.raises(ValueError):
        event_store.record_wallet_transfer("ethereum", {
            "stream": "wallets",
            "event_id": "bad-direction:1",
            "tx_hash": None,
            "log_index": None,
            "wallet": "0x" + "1" * 40,
            "contract": "0x" + "2" * 40,
            "direction": bad_direction,
            "amount_raw": 100,
            "decimals": 6,
            "block_height": 100,
        })
