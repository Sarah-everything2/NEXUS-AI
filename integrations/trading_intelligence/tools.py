"""Read-only tools exposing shared NEXUS trading intelligence."""
from integrations.trading_intelligence.risk import calculate_position_size
from integrations.trading_intelligence.strategy import score_market_signal
from integrations.trading_intelligence.wallet_intelligence import analyze_wallet_event

def trading_calculate_position_size(balance, risk_percent, entry_price, stop_price,
                                    max_notional=None):
    return calculate_position_size(
        balance, risk_percent, entry_price, stop_price, max_notional
    )

def trading_score_market_signal(market):
    return score_market_signal(market)

def trading_analyze_wallet_event(event, watchlist):
    return analyze_wallet_event(event, watchlist)
