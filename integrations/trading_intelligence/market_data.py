"""Shared, validated market evidence contract for NEXUS trading intelligence."""
from datetime import datetime, timezone
import math


SCHEMA_VERSION = 1
SUPPORTED_CHAINS = {"solana", "bnb", "ethereum", "base"}


def _number(value, name, *, allow_zero=False):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a finite number.")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{name} must be a finite number.") from None
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number.")
    if result < 0 or (result == 0 and not allow_zero):
        qualifier = "non-negative" if allow_zero else "greater than zero"
        raise ValueError(f"{name} must be {qualifier}.")
    return result


def _timestamp(value, name="observed_at"):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be an ISO-8601 timestamp.")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{name} must be an ISO-8601 timestamp.") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone.")
    return parsed.astimezone(timezone.utc)


def normalize_market_observation(payload, *, now=None, max_age_seconds=300):
    """Validate and normalize one provider observation; never fetches or trades."""
    if not isinstance(payload, dict):
        raise ValueError("Market observation must be an object.")

    chain = payload.get("chain")
    if not isinstance(chain, str) or chain.lower() not in SUPPORTED_CHAINS:
        raise ValueError("Unsupported market-data chain.")
    chain = chain.lower()

    source = payload.get("source")
    if not isinstance(source, str) or not source.strip() or len(source) > 64:
        raise ValueError("A valid market-data source is required.")

    base_asset = payload.get("base_asset")
    quote_asset = payload.get("quote_asset")
    for name, value in (("base_asset", base_asset), ("quote_asset", quote_asset)):
        if not isinstance(value, str) or not value.strip() or len(value) > 128:
            raise ValueError(f"{name} must be a non-empty string of at most 128 characters.")

    observed_at = _timestamp(payload.get("observed_at"))
    reference_time = _timestamp(now) if isinstance(now, str) else now
    if reference_time is None:
        reference_time = datetime.now(timezone.utc)
    if not isinstance(reference_time, datetime) or reference_time.tzinfo is None:
        raise ValueError("now must be a timezone-aware datetime or ISO-8601 string.")
    reference_time = reference_time.astimezone(timezone.utc)

    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 0:
        raise ValueError("max_age_seconds must be a non-negative integer.")

    age_seconds = (reference_time - observed_at).total_seconds()
    if age_seconds < 0:
        freshness = "FUTURE_TIMESTAMP"
    elif age_seconds > max_age_seconds:
        freshness = "STALE"
    else:
        freshness = "FRESH"

    result = {
        "schema_version": SCHEMA_VERSION,
        "chain": chain,
        "base_asset": base_asset.strip(),
        "quote_asset": quote_asset.strip(),
        "source": source.strip(),
        "observed_at": observed_at.isoformat(),
        "price": _number(payload.get("price"), "price"),
        "liquidity_usd": None,
        "volume_24h_usd": None,
        "bid": None,
        "ask": None,
        "freshness": freshness,
        "age_seconds": round(age_seconds, 3),
        "evidence_valid": True,
        "execution_authorized": False,
    }

    for field in ("liquidity_usd", "volume_24h_usd"):
        if payload.get(field) is not None:
            result[field] = _number(payload[field], field, allow_zero=True)

    for field in ("bid", "ask"):
        if payload.get(field) is not None:
            result[field] = _number(payload[field], field)

    if result["bid"] is not None and result["ask"] is not None:
        if result["bid"] > result["ask"]:
            raise ValueError("Bid cannot exceed ask.")

    return result


def normalize_ohlcv_candle(candle):
    """Validate one OHLCV candle: [timestamp_ms, open, high, low, close, volume]."""
    if not isinstance(candle, (list, tuple)) or len(candle) != 6:
        raise ValueError("OHLCV candle must contain six values.")

    timestamp_ms, open_price, high, low, close, volume = candle
    if isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int) or timestamp_ms < 0:
        raise ValueError("Candle timestamp must be a non-negative integer.")

    values = {
        "open": _number(open_price, "open"),
        "high": _number(high, "high"),
        "low": _number(low, "low"),
        "close": _number(close, "close"),
        "volume": _number(volume, "volume", allow_zero=True),
    }

    if values["high"] < max(values["open"], values["close"], values["low"]):
        raise ValueError("Candle high is inconsistent.")
    if values["low"] > min(values["open"], values["close"], values["high"]):
        raise ValueError("Candle low is inconsistent.")

    return {
        "timestamp_ms": timestamp_ms,
        **values,
        "evidence_valid": True,
        "execution_authorized": False,
    }
