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

def fetch_public_ticker(exchange_id, symbol):
    try:
        import ccxt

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

        return {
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

    except ImportError:
        return {"status": "UNAVAILABLE", "reason": "CCXT is not installed."}
    except Exception as exc:
        return {"status": "ERROR", "reason": str(exc)[:300]}
