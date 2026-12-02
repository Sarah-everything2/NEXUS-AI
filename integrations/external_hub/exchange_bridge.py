"""Optional CCXT exchange adapter. Orders are blocked by default."""
def exchange_status():
    try:
        import ccxt
        return {"available": True, "version": getattr(ccxt, "__version__", "unknown")}
    except ImportError:
        return {"available": False, "install": "python -m pip install ccxt"}

def create_order(exchange, symbol, order_type, side, amount, price=None,
                 approved=False, live_enabled=False):
    if not approved or not live_enabled:
        return {"status": "BLOCKED",
                "reason": "Explicit order approval and live-enabled exchange configuration required."}
    if not all((symbol, order_type, side)) or float(amount) <= 0:
        return {"status": "BLOCKED", "reason": "Invalid order parameters."}
    try:
        import ccxt
        if not hasattr(ccxt, exchange):
            return {"status": "ERROR", "reason": "Unknown CCXT exchange."}
        client = getattr(ccxt, exchange)({"enableRateLimit": True})
        return {"status": "BLOCKED",
                "reason": "Exchange credentials and transaction-specific risk controls must be connected before order routing."}
    except ImportError:
        return {"status": "UNAVAILABLE", "reason": "CCXT is not installed."}
