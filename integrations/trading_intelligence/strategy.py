import math

def _number(value, name, *, minimum=None):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} must be numeric.") from None
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite.")
    if minimum is not None and result < minimum:
        raise ValueError(f"{name} is below its permitted minimum.")
    return result

def score_market_signal(market):
    """Score supplied market observations; does not issue a trade instruction."""
    if not isinstance(market, dict):
        raise ValueError("Market observations must be an object.")

    price = _number(market.get("price"), "price", minimum=0.000000001)
    sma = _number(market.get("sma"), "sma", minimum=0.000000001)
    momentum = _number(market.get("momentum_pct", 0), "momentum_pct")
    volume_ratio = _number(market.get("volume_ratio", 1), "volume_ratio", minimum=0)
    liquidity = _number(market.get("liquidity_usd", 0), "liquidity_usd", minimum=0)

    flags = market.get("risk_flags", [])
    if not isinstance(flags, list) or len(flags) > 30:
        raise ValueError("risk_flags must be a list of at most 30 items.")

    flags = [
        str(flag).strip().lower()[:40]
        for flag in flags
        if isinstance(flag, str) and flag.strip()
    ]

    score = 50
    reasons = []

    if price > sma:
        score += 15
        reasons.append("Price above supplied moving average")
    elif price < sma:
        score -= 15
        reasons.append("Price below supplied moving average")

    score += max(-15, min(15, momentum * 1.5))
    if momentum:
        reasons.append("Momentum observation included")

    if volume_ratio >= 2:
        score += 10
        reasons.append("Elevated volume")
    elif volume_ratio < 0.5:
        score -= 8
        reasons.append("Low relative volume")

    if liquidity < 10000:
        score -= 15
        reasons.append("Low reported liquidity")

    critical = {
        "honeypot", "rug", "rugpull", "blacklist",
        "malicious_contract", "sell_blocked"
    }
    if any(flag in critical for flag in flags):
        score = min(score, 10)
        reasons.append("Critical risk flag supplied")

    score = max(0, min(100, round(score)))
    label = "WATCH"
    if score >= 70:
        label = "POSITIVE_SETUP"
    elif score <= 30:
        label = "HIGH_RISK_OR_WEAK"

    return {
        "score": score,
        "classification": label,
        "reasons": reasons,
        "risk_flags": flags,
        "trade_instruction": False,
        "source_warning": "Scores depend on supplied data and are not independently verified."
    }
