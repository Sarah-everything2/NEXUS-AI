from integrations.trading_intelligence import pipeline, evm_swaps
from integrations.web3 import pool_registry


POOL = "0x" + "a" * 40
TX = "0x" + "b" * 64
SENDER = "0x" + "1" * 40
RECIPIENT = "0x" + "2" * 40


def _word(value):
    return format(value, "064x")


def _v3_payload():
    return {
        "address": POOL,
        "transaction_hash": TX,
        "log_index": 4,
        "topics": [
            evm_swaps.UNISWAP_V3_SWAP_TOPIC,
            "0x" + _word(int(SENDER, 16)),
            "0x" + _word(int(RECIPIENT, 16)),
        ],
        "data": "0x" + "".join([
            _word(100),
            _word((1 << 256) - 200),
            _word(1 << 96),
            _word(1000),
            _word(0),
        ]),
    }


def _stored_event(payload):
    return {
        "event_id": TX + ":4",
        "block_height": 123,
        "observed_at": "test",
        "payload": payload,
    }


def test_pipeline_decodes_swap_without_claiming_pool_or_trader_verified(monkeypatch):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [_stored_event(_v3_payload())],
    )

    result = pipeline.analyze_chain_events(
        "ethereum", "swaps", [], limit=10
    )

    event = result["events"][0]
    assert result["decoded_swaps"] == 1
    assert result["verified_swaps"] == 0
    assert event["status"] == "DECODED_SWAP_POOL_UNVERIFIED"
    assert event["event_type"] == "pool_swap"
    assert event["pool_verified"] is False
    assert event["trader_wallet"] is None
    assert event["trade_direction"] == "unknown"
    assert event["candidate_for_copy_trade"] is False
    assert result["execution"] is False


def test_pipeline_can_verify_v3_pool_when_explicitly_enabled(monkeypatch):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [_stored_event(_v3_payload())],
    )
    calls = []

    def verify(chain, pool):
        calls.append((chain, pool))
        return {
            "status": "VERIFIED_UNISWAP_V3_POOL",
            "pool_verified": True,
            "factory": pool_registry.FACTORIES["ethereum"]["uniswap_v3"],
        }

    monkeypatch.setattr(
        pool_registry, "verify_uniswap_v3_pool", verify
    )

    result = pipeline.analyze_chain_events(
        "ethereum", "swaps", [], limit=10, verify_swap_pools=True
    )

    event = result["events"][0]
    assert calls == [("ethereum", POOL)]
    assert result["verified_swaps"] == 1
    assert event["status"] == "VERIFIED_UNISWAP_V3_POOL"
    assert event["pool_verified"] is True
    # Pool verification is not trader attribution or execution permission.
    assert event["trader_wallet"] is None
    assert event["trade_direction_verified"] is False
    assert event["candidate_for_copy_trade"] is False
    assert event["execution"] is False


def test_pipeline_caches_repeated_pool_verification(monkeypatch):
    payload = _v3_payload()
    second = dict(payload)
    second["transaction_hash"] = "0x" + "c" * 64
    second["log_index"] = 5

    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [
            _stored_event(payload),
            _stored_event(second),
        ],
    )
    calls = []

    def verify(chain, pool):
        calls.append((chain, pool))
        return {
            "status": "VERIFIED_UNISWAP_V3_POOL",
            "pool_verified": True,
        }

    monkeypatch.setattr(
        pool_registry, "verify_uniswap_v3_pool", verify
    )

    result = pipeline.analyze_chain_events(
        "ethereum", "swaps", [], limit=10, verify_swap_pools=True
    )

    assert len(calls) == 1
    assert result["decoded_swaps"] == 2
    assert result["verified_swaps"] == 2


def test_pool_verification_error_never_becomes_verified(monkeypatch):
    monkeypatch.setattr(
        pipeline.event_store,
        "list_events",
        lambda *args, **kwargs: [_stored_event(_v3_payload())],
    )

    def fail(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(pool_registry, "verify_uniswap_v3_pool", fail)

    result = pipeline.analyze_chain_events(
        "ethereum", "swaps", [], limit=10, verify_swap_pools=True
    )

    event = result["events"][0]
    assert event["status"] == "POOL_VERIFICATION_ERROR"
    assert event["pool_verified"] is False
    assert result["pool_verification_errors"] == 1
    assert result["verified_swaps"] == 0


def test_verification_flag_must_be_boolean():
    import pytest

    with pytest.raises(ValueError):
        pipeline.analyze_chain_events(
            "ethereum", "swaps", [], verify_swap_pools="yes"
        )
