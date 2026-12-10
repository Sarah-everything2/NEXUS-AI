import pytest

from integrations.trading_intelligence.backtesting import run_backtest


def candle(ts, open_price, high, low, close, volume=1):
    return [ts, open_price, high, low, close, volume]


def rising_candles(final_high=12.5, final_low=11.5):
    return [
        candle(1000, 10, 10.1, 9.9, 10, 1),
        candle(2000, 10, 11.1, 9.9, 11, 1),
        candle(3000, 11, 12, 10.5, 11.8, 1),
        candle(4000, 11.8, final_high, final_low, 12, 1),
    ]


def options():
    return {
        "initial_cash": 1000,
        "risk_percent": 1,
        "max_position_pct": 50,
        "stop_loss_pct": 10,
        "take_profit_pct": 10,
        "fee_bps": 0,
        "slippage_bps": 0,
        "liquidity_usd": 10000,
        "sma_window": 2,
        "momentum_lookback": 1,
        "volume_window": 1,
        "entry_score": 70,
        "exit_score": 50,
    }


def test_backtest_opens_on_next_candle_not_signal_candle():
    result = run_backtest(rising_candles(), **options())

    assert result["trades_count"] == 1
    trade = result["trades"][0]
    assert trade["entry_timestamp_ms"] == 3000
    assert trade["entry_price"] == 11


def test_backtest_applies_take_profit():
    candles = rising_candles(final_high=13, final_low=11.5)
    result = run_backtest(candles, **options())

    assert result["trades_count"] == 1
    assert result["trades"][0]["exit_reason"] == "take_profit"
    assert result["trades"][0]["net_pnl"] > 0


def test_stop_loss_wins_when_both_levels_are_touched():
    candles = rising_candles(final_high=13, final_low=9)
    result = run_backtest(candles, **options())

    assert result["trades_count"] == 1
    assert result["trades"][0]["exit_reason"] == "stop_loss"
    assert result["trades"][0]["net_pnl"] < 0


def test_fees_and_slippage_are_included():
    result = run_backtest(
        rising_candles(final_high=13, final_low=11.5),
        **{
            **options(),
            "fee_bps": 20,
            "slippage_bps": 10,
        },
    )

    assert result["fees_paid"] > 0
    assert result["trades"][0]["entry_price"] > 11
    assert result["trades"][0]["exit_price"] < 12.1


def test_backtest_is_permanently_non_executing():
    result = run_backtest(rising_candles(), **options())

    assert result["read_only"] is True
    assert result["execution"] is False
    assert result["execution_authorized"] is False
    assert result["live_orders_submitted"] is False
    assert all(
        trade["execution"] is False
        for trade in result["trades"]
    )


def test_backtest_rejects_unsorted_timestamps():
    candles = rising_candles()
    candles[2][0] = 1000

    with pytest.raises(ValueError, match="strictly increasing"):
        run_backtest(candles, **options())


def test_backtest_rejects_invalid_ohlcv():
    candles = rising_candles()
    candles[1] = candle(2000, 10, 9, 8, 11, 1)

    with pytest.raises(ValueError, match="inconsistent"):
        run_backtest(candles, **options())


def test_backtest_rejects_invalid_parameters():
    with pytest.raises(ValueError):
        run_backtest(
            rising_candles(),
            **{**options(), "fee_bps": 2000},
        )


def test_backtest_rejects_exit_threshold_above_entry():
    with pytest.raises(ValueError, match="lower than entry_score"):
        run_backtest(
            rising_candles(),
            **{
                **options(),
                "entry_score": 60,
                "exit_score": 70,
            },
        )


def test_backtest_returns_equity_curve_and_metrics():
    result = run_backtest(rising_candles(), **options())

    assert result["status"] == "COMPLETED"
    assert result["candles_processed"] == 4
    assert len(result["equity_curve"]) == 4
    assert result["ending_cash"] > 0
    assert result["max_drawdown_pct"] >= 0
    assert result["win_rate_pct"] >= 0
