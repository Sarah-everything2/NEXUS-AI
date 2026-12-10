"""Public exchange market-data adapter using CCXT."""

def list_supported_exchanges():
    try:
        import ccxt
        return {
            "status": "SUCCESS",
            "exchanges": sorted(ccxt.exchanges)
        }
    except ImportError:
        return {
            "status": "UNAVAILABLE",
            "reason": "Install CCXT first."
        }

def fetch_public_ticker(exchange_id, symbol, chain=None):
    """Fetch a public ticker and optionally attach normalized chain evidence."""
    try:
        import ccxt
        from datetime import datetime, timezone

        if exchange_id not in ccxt.exchanges:
            return {"status": "ERROR", "reason": "Unsupported exchange."}

        exchange_class = getattr(ccxt, exchange_id)
        exchange = exchange_class({
            "enableRateLimit": True,
            "timeout": 15000
        })

        if exchange.has.get("fetchTicker") is not True:
            return {
                "status": "UNSUPPORTED",
                "reason": "Ticker endpoint unavailable."
            }

        ticker = exchange.fetch_ticker(symbol)

        result = {
            "status": "SUCCESS",
            "exchange": exchange_id,
            "symbol": symbol,
            "last": ticker.get("last"),
            "bid": ticker.get("bid"),
            "ask": ticker.get("ask"),
            "base_volume": ticker.get("baseVolume"),
            "quote_volume": ticker.get("quoteVolume"),
            "timestamp": ticker.get("timestamp")
        }

        if chain is not None:
            from integrations.trading_intelligence.market_data import (
                normalize_market_observation,
            )

            if not isinstance(symbol, str) or "/" not in symbol:
                raise ValueError("A BASE/QUOTE market symbol is required.")

            base_asset, quote_asset = symbol.split("/", 1)
            quote_asset = quote_asset.split(":", 1)[0]

            if not base_asset or not quote_asset:
                raise ValueError("Invalid BASE/QUOTE market symbol.")

            timestamp = ticker.get("timestamp")
            if (
                isinstance(timestamp, (int, float))
                and not isinstance(timestamp, bool)
            ):
                observed_at = datetime.fromtimestamp(
                    timestamp / 1000,
                    tz=timezone.utc
                )
            else:
                observed_at = datetime.now(timezone.utc)

            result["market_evidence"] = normalize_market_observation({
                "chain": chain,
                "base_asset": base_asset,
                "quote_asset": quote_asset,
                "source": f"CCXT:{exchange_id}",
                "observed_at": observed_at.isoformat(),
                "price": ticker.get("last"),
                "bid": ticker.get("bid"),
                "ask": ticker.get("ask"),
            })

        return result

    except ImportError:
        return {"status": "UNAVAILABLE", "reason": "CCXT is not installed."}
    except Exception:
        return {"status": "ERROR", "reason": "Public ticker request failed."}


def fetch_public_ohlcv(exchange_id, symbol, timeframe="1h", limit=200):
    """Fetch bounded public OHLCV history and normalize each candle."""
    try:
        import ccxt
        from integrations.trading_intelligence.market_data import (
            normalize_ohlcv_candle,
        )

        if exchange_id not in ccxt.exchanges:
            return {"status": "ERROR", "reason": "Unsupported exchange."}

        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            return {
                "status": "ERROR",
                "reason": "OHLCV limit must be between 1 and 1000."
            }

        if not isinstance(timeframe, str) or not timeframe or len(timeframe) > 12:
            return {"status": "ERROR", "reason": "Invalid OHLCV timeframe."}

        exchange_class = getattr(ccxt, exchange_id)
        exchange = exchange_class({
            "enableRateLimit": True,
            "timeout": 15000
        })

        if exchange.has.get("fetchOHLCV") is not True:
            return {
                "status": "UNSUPPORTED",
                "reason": "OHLCV endpoint unavailable."
            }

        raw_candles = exchange.fetch_ohlcv(
            symbol,
            timeframe=timeframe,
            limit=limit
        )

        if not isinstance(raw_candles, list):
            return {
                "status": "ERROR",
                "reason": "Exchange returned invalid OHLCV data."
            }

        candles = [
            normalize_ohlcv_candle(candle)
            for candle in raw_candles[:limit]
        ]

        return {
            "status": "SUCCESS",
            "exchange": exchange_id,
            "symbol": symbol,
            "timeframe": timeframe,
            "count": len(candles),
            "candles": candles,
            "read_only": True,
        }

    except ImportError:
        return {"status": "UNAVAILABLE", "reason": "CCXT is not installed."}
    except Exception:
        return {"status": "ERROR", "reason": "Public OHLCV request failed."}
