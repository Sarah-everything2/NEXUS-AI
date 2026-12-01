def analyze_wallet_event(event, watchlist, *, chain="evm"):
    """Identify a watched-wallet event using the chain's address rules."""
    if chain not in {"evm", "ethereum", "bnb", "base", "solana"}:
        raise ValueError("Unsupported wallet address chain.")
    if not isinstance(event, dict):
        raise ValueError("Wallet event must be an object.")
    if not isinstance(watchlist, list) or len(watchlist) > 500:
        raise ValueError("Watchlist must contain at most 500 addresses.")

    address = event.get("wallet")
    if not isinstance(address, str) or not address.strip() or len(address) > 100:
        raise ValueError("Event wallet address is invalid.")

    # Solana Base58 addresses are case-sensitive. EVM hex addresses
    # are compared case-insensitively.
    if chain == "solana":
        watched = {
            item.strip()
            for item in watchlist
            if isinstance(item, str) and item.strip() and len(item) <= 100
        }
        matched = address.strip() in watched
    else:
        watched = {
            item.strip().lower()
            for item in watchlist
            if isinstance(item, str) and item.strip() and len(item) <= 100
        }
        matched = address.strip().lower() in watched

    side = event.get("side")
    if not isinstance(side, str):
        side = "unknown"
    side = side.strip().lower()
    if side not in {"buy", "sell", "transfer", "unknown"}:
        side = "unknown"

    amount = event.get("amount_usd")
    try:
        amount = float(amount)
        if amount < 0 or amount != amount or amount in (float("inf"), float("-inf")):
            amount = None
    except (TypeError, ValueError, OverflowError):
        amount = None

    return {
        "wallet": address[:100],
        "watchlist_match": matched,
        "side": side,
        "amount_usd": amount,
        "candidate": bool(matched and side == "buy" and amount is not None and amount > 0),
        "execution": False,
        "notice": "A wallet event is an unverified research signal, not an instruction to copy a trade."
    }
