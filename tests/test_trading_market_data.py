import pytest

from integrations.trading_intelligence.market_data import (
    normalize_market_observation,
    normalize_ohlcv_candle,
)


NOW = "2026-12-03T12:00:00+00:00"


def observation(**overrides):
    data = {
        "chain": "ethereum",
        "base_asset": "0x" + "1" * 40,
        "quote_asset": "USDC",
        "source": "test-provider",
        "observed_at": NOW,
        "price": "1.25",
        "liquidity_usd": "25000",
        "volume_24h_usd": "5000",
        "bid": "1.24",
        "ask": "1.26",
    }
    data.update(overrides)
    return data


def test_market_observation_normalizes_valid_data():
    result = normalize_market_observation(observation(), now=NOW)

    assert result["schema_version"] == 1
    assert result["chain"] == "ethereum"
    assert result["price"] == 1.25
    assert result["liquidity_usd"] == 25000
    assert result["freshness"] == "FRESH"
    assert result["evidence_valid"] is True
    assert result["execution_authorized"] is False


@pytest.mark.parametrize("chain", ["solana", "bnb", "ethereum", "base"])
def test_all_supported_chains_are_accepted(chain):
    result = normalize_market_observation(
        observation(chain=chain), now=NOW
    )
    assert result["chain"] == chain


def test_stale_market_data_is_marked_not_silently_accepted_as_fresh():
    result = normalize_market_observation(
        observation(observed_at="2026-12-03T11:00:00+00:00"),
        now=NOW,
    )
    assert result["freshness"] == "STALE"
    assert result["evidence_valid"] is True


def test_future_timestamp_is_flagged():
    result = normalize_market_observation(
        observation(observed_at="2026-12-03T13:00:00+00:00"),
        now=NOW,
    )
    assert result["freshness"] == "FUTURE_TIMESTAMP"


@pytest.mark.parametrize("price", [None, True, 0, -1, float("inf"), float("nan"), "bad"])
def test_invalid_prices_are_rejected(price):
    with pytest.raises(ValueError):
        normalize_market_observation(observation(price=price), now=NOW)


def test_timezone_is_required():
    with pytest.raises(ValueError, match="timezone"):
        normalize_market_observation(
            observation(observed_at="2026-12-03T12:00:00"),
            now=NOW,
        )


def test_inverted_bid_ask_is_rejected():
    with pytest.raises(ValueError, match="Bid"):
        normalize_market_observation(
            observation(bid="1.30", ask="1.20"),
            now=NOW,
        )


def test_invalid_chain_is_rejected():
    with pytest.raises(ValueError, match="chain"):
        normalize_market_observation(observation(chain="unknown"), now=NOW)


def test_ohlcv_candle_is_normalized():
    result = normalize_ohlcv_candle([1000, 10, 15, 9, 12, 100])

    assert result["timestamp_ms"] == 1000
    assert result["high"] == 15
    assert result["low"] == 9
    assert result["execution_authorized"] is False


@pytest.mark.parametrize("candle", [
    [1000, 10, 9, 8, 12, 100],
    [1000, 10, 15, 13, 12, 100],
    [1000, 10, 15, 9, 12, -1],
    [True, 10, 15, 9, 12, 100],
    [1000, 10, 15, 9, 12],
])
def test_invalid_ohlcv_candles_are_rejected(candle):
    with pytest.raises(ValueError):
        normalize_ohlcv_candle(candle)
