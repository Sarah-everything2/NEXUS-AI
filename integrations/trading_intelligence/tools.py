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


from integrations.trading_intelligence.pipeline import (
    analyze_solana_wallet_events,
)


def trading_analyze_solana_wallet_events(
    watchlist, stream="wallets", limit=50
):
    return analyze_solana_wallet_events(
        watchlist,
        stream=stream,
        limit=limit,
    )


from integrations.web3.event_store import (
    upsert_wallet_profile,
    list_wallet_profiles,
    list_wallet_activity,
    list_wallet_transfers,
)


def trading_register_wallet(
    chain, wallet, label=None, source="manual",
    tags=None, watchlisted=False
):
    return upsert_wallet_profile(
        chain,
        wallet,
        label=label,
        source=source,
        tags=tags,
        watchlisted=watchlisted,
    )


def trading_list_wallets(chain=None, watchlisted_only=False, limit=100):
    return list_wallet_profiles(
        chain,
        watchlisted_only=watchlisted_only,
        limit=limit,
    )


def trading_get_wallet_history(chain, wallet, limit=100):
    return list_wallet_activity(chain, wallet, limit=limit)



def trading_get_wallet_transfers(chain, wallet, limit=100):
    return list_wallet_transfers(chain, wallet, limit=limit)

# NEXUS_WALLET_EVIDENCE_PROFILE_TOOLS
def trading_get_wallet_profile(chain, wallet, history_limit=500):
    """Read-only chain-specific wallet evidence profile."""
    from integrations.trading_intelligence.wallet_profiles import (
        get_wallet_profile,
    )
    return get_wallet_profile(
        chain, wallet, history_limit=history_limit
    )


def trading_rank_wallet_profiles(chain=None, limit=100, history_limit=500):
    """Rank wallet profiles by observed activity, not profitability."""
    from integrations.trading_intelligence.wallet_profiles import (
        rank_wallet_profiles,
    )
    return rank_wallet_profiles(
        chain, limit=limit, history_limit=history_limit
    )

# Unified market assessment: shared strategy + theoretical risk sizing.
from integrations.trading_intelligence.engine import analyze_market_setup



def trading_analyze_market_setup(
    market,
    position=None,
    wallet_event=None,
    solana_events=None,
    evm_events=None,
    chain_event_request=None,
):
    return analyze_market_setup(
        market,
        position=position,
        wallet_event=wallet_event,
        solana_events=solana_events,
        evm_events=evm_events,
        chain_event_request=chain_event_request,
    )
