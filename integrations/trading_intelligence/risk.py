from decimal import Decimal, InvalidOperation

def _positive(value, name):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{name} must be a valid number.") from None
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{name} must be greater than zero.")
    return number

def calculate_position_size(balance, risk_percent, entry_price, stop_price,
                            max_notional=None):
    """Calculate theoretical position size; never places an order."""
    balance = _positive(balance, "balance")
    entry = _positive(entry_price, "entry_price")
    stop = _positive(stop_price, "stop_price")

    try:
        risk_pct = Decimal(str(risk_percent))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("risk_percent must be valid.") from None

    if not risk_pct.is_finite() or risk_pct <= 0 or risk_pct > 5:
        raise ValueError("risk_percent must be greater than 0 and at most 5.")

    distance = abs(entry - stop)
    if distance == 0:
        raise ValueError("Entry and stop prices must differ.")

    risk_budget = balance * risk_pct / Decimal("100")
    quantity = risk_budget / distance

    if max_notional is not None:
        cap = _positive(max_notional, "max_notional")
        quantity = min(quantity, cap / entry)

    notional = quantity * entry
    actual_risk = quantity * distance

    return {
        "risk_budget": str(risk_budget),
        "quantity": str(quantity),
        "notional": str(notional),
        "estimated_stop_risk": str(actual_risk),
        "risk_percent": str(actual_risk / balance * 100),
        "execution": False,
        "disclaimer": "Theoretical sizing only; excludes fees, slippage and gaps."
    }
