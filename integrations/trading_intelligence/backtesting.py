"""Read-only historical backtesting for NEXUS trading intelligence."""

import math

from integrations.trading_intelligence.market_data import normalize_ohlcv_candle
from integrations.trading_intelligence.risk import calculate_position_size
from integrations.trading_intelligence.strategy import score_market_signal


MAX_CANDLES = 10000


def _number(value, name, minimum=None, maximum=None):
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
    if maximum is not None and result > maximum:
        raise ValueError(f"{name} exceeds its permitted maximum.")

    return result


def _integer(value, name, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer.")
    if value < minimum or value > maximum:
        raise ValueError(f"{name} is outside its permitted range.")
    return value


def _normalize_candles(candles):
    if not isinstance(candles, list):
        raise ValueError("Candles must be a list.")
    if len(candles) < 3 or len(candles) > MAX_CANDLES:
        raise ValueError("Candles must contain between 3 and 10000 entries.")

    normalized = []

    for candle in candles:
        if isinstance(candle, dict):
            raw = [
                candle.get("timestamp_ms"),
                candle.get("open"),
                candle.get("high"),
                candle.get("low"),
                candle.get("close"),
                candle.get("volume"),
            ]
        else:
            raw = candle

        normalized.append(normalize_ohlcv_candle(raw))

    timestamps = [item["timestamp_ms"] for item in normalized]

    if any(
        timestamps[index] >= timestamps[index + 1]
        for index in range(len(timestamps) - 1)
    ):
        raise ValueError("Candle timestamps must be strictly increasing.")

    return normalized


def run_backtest(
    candles,
    *,
    initial_cash=10000,
    risk_percent=1,
    max_position_pct=25,
    stop_loss_pct=3,
    take_profit_pct=6,
    fee_bps=10,
    slippage_bps=5,
    liquidity_usd=0,
    sma_window=5,
    momentum_lookback=3,
    volume_window=5,
    entry_score=70,
    exit_score=50,
):
    """Run a long-only historical simulation. Never submits an order."""

    normalized = _normalize_candles(candles)

    initial_cash = _number(initial_cash, "initial_cash", 0.00000001)
    risk_percent = _number(risk_percent, "risk_percent", 0.00000001, 5)
    max_position_pct = _number(
        max_position_pct, "max_position_pct", 0.00000001, 100
    )
    stop_loss_pct = _number(
        stop_loss_pct, "stop_loss_pct", 0.00000001, 100
    )
    take_profit_pct = _number(
        take_profit_pct, "take_profit_pct", 0.00000001, 500
    )
    fee_bps = _number(fee_bps, "fee_bps", 0, 1000)
    slippage_bps = _number(slippage_bps, "slippage_bps", 0, 1000)
    liquidity_usd = _number(liquidity_usd, "liquidity_usd", 0)

    sma_window = _integer(sma_window, "sma_window", 2, 500)
    momentum_lookback = _integer(
        momentum_lookback, "momentum_lookback", 1, 500
    )
    volume_window = _integer(volume_window, "volume_window", 1, 500)

    entry_score = _number(entry_score, "entry_score", 0, 100)
    exit_score = _number(exit_score, "exit_score", 0, 100)

    if exit_score >= entry_score:
        raise ValueError("exit_score must be lower than entry_score.")

    fee_rate = fee_bps / 10000
    slippage_rate = slippage_bps / 10000

    cash = initial_cash
    position = None
    pending_action = None
    trades = []
    equity_curve = []
    total_fees = 0.0

    def close_position(raw_price, timestamp_ms, reason):
        nonlocal cash, position, total_fees

        if position is None:
            return

        exit_price = raw_price * (1 - slippage_rate)
        exit_notional = position["quantity"] * exit_price
        exit_fee = exit_notional * fee_rate

        cash += exit_notional - exit_fee
        total_fees += exit_fee

        gross_pnl = (
            position["quantity"]
            * (exit_price - position["entry_price"])
        )
        net_pnl = gross_pnl - position["entry_fee"] - exit_fee

        trades.append({
            "entry_timestamp_ms": position["entry_timestamp_ms"],
            "exit_timestamp_ms": timestamp_ms,
            "entry_price": position["entry_price"],
            "exit_price": exit_price,
            "quantity": position["quantity"],
            "entry_fee": position["entry_fee"],
            "exit_fee": exit_fee,
            "gross_pnl": gross_pnl,
            "net_pnl": net_pnl,
            "return_pct": (
                net_pnl
                / (position["quantity"] * position["entry_price"])
                * 100
            ),
            "exit_reason": reason,
            "execution": False,
        })

        position = None

    def open_position(raw_price, timestamp_ms):
        nonlocal cash, position, total_fees

        entry_price = raw_price * (1 + slippage_rate)
        stop_price = entry_price * (1 - stop_loss_pct / 100)

        max_notional = min(
            cash,
            initial_cash * max_position_pct / 100,
        )

        if max_notional <= 0:
            return

        sizing = calculate_position_size(
            balance=cash,
            risk_percent=risk_percent,
            entry_price=entry_price,
            stop_price=stop_price,
            max_notional=max_notional,
        )

        quantity = float(sizing["quantity"])

        # Include entry fees in the cash constraint.
        affordable_quantity = cash / (
            entry_price * (1 + fee_rate)
        )
        quantity = min(quantity, affordable_quantity)

        if not math.isfinite(quantity) or quantity <= 0:
            return

        notional = quantity * entry_price
        entry_fee = notional * fee_rate

        if notional + entry_fee > cash:
            return

        cash -= notional + entry_fee
        total_fees += entry_fee

        position = {
            "entry_price": entry_price,
            "quantity": quantity,
            "entry_fee": entry_fee,
            "entry_timestamp_ms": timestamp_ms,
            "stop_price": stop_price,
            "take_price": entry_price * (
                1 + take_profit_pct / 100
            ),
        }

    closes = [item["close"] for item in normalized]
    volumes = [item["volume"] for item in normalized]

    first_signal_index = max(
        sma_window - 1,
        momentum_lookback,
        volume_window,
    )

    for index, candle in enumerate(normalized):
        timestamp_ms = candle["timestamp_ms"]

        # Execute decisions generated by the previous completed candle.
        if pending_action == "ENTER" and position is None:
            open_position(candle["open"], timestamp_ms)

        elif pending_action == "EXIT" and position is not None:
            close_position(
                candle["open"],
                timestamp_ms,
                "signal_exit",
            )

        pending_action = None

        # Intrabar stop/target checks. If both are touched,
        # assume the stop was reached first (conservative assumption).
        if position is not None:
            stop_hit = candle["low"] <= position["stop_price"]
            take_hit = candle["high"] >= position["take_price"]

            if stop_hit:
                raw_exit = min(
                    candle["open"],
                    position["stop_price"],
                )
                close_position(
                    raw_exit,
                    timestamp_ms,
                    "stop_loss",
                )
            elif take_hit:
                raw_exit = max(
                    candle["open"],
                    position["take_price"],
                )
                close_position(
                    raw_exit,
                    timestamp_ms,
                    "take_profit",
                )

        # Indicators use only data available at this candle's close.
        if index >= first_signal_index:
            sma_values = closes[index - sma_window + 1:index + 1]
            previous_volumes = volumes[index - volume_window:index]

            sma = sum(sma_values) / sma_window
            previous_price = closes[index - momentum_lookback]

            momentum_pct = (
                (candle["close"] / previous_price) - 1
            ) * 100

            average_volume = sum(previous_volumes) / volume_window

            volume_ratio = (
                candle["volume"] / average_volume
                if average_volume > 0
                else 1.0
            )

            signal = score_market_signal({
                "price": candle["close"],
                "sma": sma,
                "momentum_pct": momentum_pct,
                "volume_ratio": volume_ratio,
                "liquidity_usd": liquidity_usd,
                "risk_flags": [],
            })

            if position is None and signal["score"] >= entry_score:
                pending_action = "ENTER"
            elif position is not None and signal["score"] < exit_score:
                pending_action = "EXIT"

        mark_to_market = (
            cash + position["quantity"] * candle["close"]
            if position is not None
            else cash
        )

        equity_curve.append({
            "timestamp_ms": timestamp_ms,
            "equity": mark_to_market,
        })

    # Close any remaining simulated position at the final close.
    if position is not None:
        final_candle = normalized[-1]
        close_position(
            final_candle["close"],
            final_candle["timestamp_ms"],
            "end_of_test",
        )

        equity_curve[-1]["equity"] = cash

    net_profit = cash - initial_cash

    peaks = []
    peak = initial_cash
    max_drawdown_pct = 0.0

    for point in equity_curve:
        peak = max(peak, point["equity"])
        drawdown = (
            (peak - point["equity"]) / peak * 100
            if peak > 0
            else 0.0
        )
        max_drawdown_pct = max(max_drawdown_pct, drawdown)

    winning_trades = [
        trade for trade in trades if trade["net_pnl"] > 0
    ]
    losing_trades = [
        trade for trade in trades if trade["net_pnl"] < 0
    ]

    gross_profit = sum(
        trade["net_pnl"] for trade in winning_trades
    )
    gross_loss = abs(sum(
        trade["net_pnl"] for trade in losing_trades
    ))

    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0
        else None
    )

    return {
        "status": "COMPLETED",
        "candles_processed": len(normalized),
        "trades_count": len(trades),
        "winning_trades": len(winning_trades),
        "losing_trades": len(losing_trades),
        "win_rate_pct": (
            len(winning_trades) / len(trades) * 100
            if trades else 0.0
        ),
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "net_profit": net_profit,
        "return_pct": net_profit / initial_cash * 100,
        "profit_factor": profit_factor,
        "max_drawdown_pct": max_drawdown_pct,
        "fees_paid": total_fees,
        "starting_cash": initial_cash,
        "ending_cash": cash,
        "trades": trades,
        "equity_curve": equity_curve,
        "read_only": True,
        "execution": False,
        "execution_authorized": False,
        "live_orders_submitted": False,
        "warning": (
            "Historical simulation only. Results exclude market impact, "
            "intrabar ordering uncertainty and real execution guarantees."
        ),
    }
