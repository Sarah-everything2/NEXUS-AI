from datetime import datetime, timezone
from types import SimpleNamespace
import sys

import pytest

from integrations.external_hub.market_data import (
    fetch_public_ticker,
    fetch_public_ohlcv,
)
from integrations.web3 import client as web3_client


class FakeExchange:
    def __init__(self, config):
        self.has = {
            "fetchTicker": True,
            "fetchOHLCV": True,
        }

    def fetch_ticker(self, symbol):
        timestamp = int(datetime.now(timezone.utc).timestamp() * 1000)
        return {
            "last": 12.5,
            "bid": 12.4,
            "ask": 12.6,
            "baseVolume": 10,
            "quoteVolume": 125,
            "timestamp": timestamp,
        }

    def fetch_ohlcv(self, symbol, timeframe, limit):
        timestamp = int(datetime.now(timezone.utc).timestamp() * 1000)
        return [[timestamp, 10, 12, 9, 11, 100]][:limit]


@pytest.fixture
def fake_ccxt(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "ccxt",
        SimpleNamespace(
            exchanges=["binance"],
            binance=FakeExchange,
        ),
    )


def test_ticker_preserves_fields_and_adds_explicit_chain_evidence(fake_ccxt):
    result = fetch_public_ticker(
        "binance",
        "BTC/USDT",
        chain="ethereum",
    )

    assert result["status"] == "SUCCESS"
    assert result["last"] == 12.5
    assert result["market_evidence"]["chain"] == "ethereum"
    assert result["market_evidence"]["source"] == "CCXT:binance"
    assert result["market_evidence"]["execution_authorized"] is False


def test_ticker_does_not_guess_chain(fake_ccxt):
    result = fetch_public_ticker("binance", "BTC/USDT")

    assert result["status"] == "SUCCESS"
    assert "market_evidence" not in result


def test_ticker_rejects_invalid_chain_evidence(fake_ccxt):
    result = fetch_public_ticker(
        "binance",
        "BTC/USDT",
        chain="unknown-chain",
    )

    assert result["status"] == "ERROR"


def test_ohlcv_returns_validated_read_only_candles(fake_ccxt):
    result = fetch_public_ohlcv(
        "binance",
        "BTC/USDT",
        limit=1,
    )

    assert result["status"] == "SUCCESS"
    assert result["count"] == 1
    assert result["candles"][0]["close"] == 11.0
    assert result["candles"][0]["execution_authorized"] is False


def test_ohlcv_rejects_excessive_limit(fake_ccxt):
    result = fetch_public_ohlcv(
        "binance",
        "BTC/USDT",
        limit=5000,
    )

    assert result["status"] == "ERROR"


def test_dexscreener_attaches_normalized_evidence(monkeypatch):
    token = "So11111111111111111111111111111111111111112"

    monkeypatch.setattr(
        web3_client,
        "_bounded_request",
        lambda *args, **kwargs: {
            "pairs": [{
                "chainId": "solana",
                "pairAddress": "pair-address",
                "dexId": "test-dex",
                "baseToken": {
                    "address": token,
                    "name": "Wrapped SOL",
                    "symbol": "SOL",
                },
                "quoteToken": {
                    "address": "USDC-address",
                    "symbol": "USDC",
                },
                "priceUsd": "150.25",
                "liquidity": {"usd": 10000},
                "volume": {"h24": 5000},
                "url": "https://dexscreener.com/solana/example",
            }]
        },
    )

    result = web3_client.token_market("solana", token)
    evidence = result["pairs"][0]["market_evidence"]

    assert result["pairs_found"] == 1
    assert evidence["chain"] == "solana"
    assert evidence["source"] == "DexScreener"
    assert evidence["quote_asset"] == "USD"
    assert evidence["price"] == 150.25
    assert evidence["liquidity_usd"] == 10000
    assert evidence["execution_authorized"] is False


def test_dexscreener_missing_price_does_not_create_evidence(monkeypatch):
    token = "So11111111111111111111111111111111111111112"

    monkeypatch.setattr(
        web3_client,
        "_bounded_request",
        lambda *args, **kwargs: {
            "pairs": [{
                "chainId": "solana",
                "baseToken": {
                    "address": token,
                    "name": "Wrapped SOL",
                    "symbol": "SOL",
                },
                "priceUsd": None,
            }]
        },
    )

    result = web3_client.token_market("solana", token)

    assert result["pairs"][0]["market_evidence"] is None
