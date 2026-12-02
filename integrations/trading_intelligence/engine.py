"""Shared NEXUS trading intelligence orchestration.

Combines market scoring, theoretical risk sizing, and existing wallet-event
analysis. This module never places orders or signs/submits transactions.
"""

import inspect

from integrations.trading_intelligence.strategy import score_market_signal
from integrations.trading_intelligence.risk import calculate_position_size


def _run_existing_analyzer(name, payload):
    """Invoke an existing analysis wrapper without bypassing its validation."""
    from integrations.trading_intelligence import tools as trading_tools

    analyzer = getattr(trading_tools, name, None)
    if not callable(analyzer):
        raise RuntimeError(f"Existing analyzer is unavailable: {name}")

    signature = inspect.signature(analyzer)
    parameters = list(signature.parameters.values())
    required = [
        p for p in parameters
        if p.default is inspect.Parameter.empty
        and p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    ]

    if len(required) == 1:
        return analyzer(payload)

    if isinstance(payload, dict):
        accepted = {
            p.name for p in parameters
            if p.kind in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            )
        }
        kwargs = {key: value for key, value in payload.items()
                  if key in accepted}
        if all(p.name in kwargs for p in required):
            return analyzer(**kwargs)

    raise ValueError(
        f"Cannot safely map supplied data to existing analyzer: {name}"
    )



def _evidence_count(payload, count_key, list_key):
    """Return a bounded, non-negative evidence count without guessing."""
    if not isinstance(payload, dict):
        return 0

    count = payload.get(count_key)
    if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
        return count

    items = payload.get(list_key)
    if isinstance(items, list):
        return len(items)

    return 0


def _build_unified_signal_evidence(
    market_assessment,
    wallet_intelligence=None,
    solana_intelligence=None,
    evm_intelligence=None,
    persisted_chain_analysis=None,
):
    """Normalize source metadata without combining incomparable scores."""
    if not isinstance(market_assessment, dict):
        raise ValueError("Market assessment must be an object.")

    sources = []
    warnings = []

    sources.append({
        "source": "market",
        "status": "AVAILABLE",
        "observations": 1,
        "score": market_assessment.get("score"),
        "classification": market_assessment.get("classification"),
    })

    market_warning = market_assessment.get("source_warning")
    if isinstance(market_warning, str) and market_warning:
        warnings.append({"source": "market", "warning": market_warning})

    if wallet_intelligence is not None:
        if not isinstance(wallet_intelligence, dict):
            raise ValueError("Wallet intelligence must be an object.")

        sources.append({
            "source": "wallet",
            "status": "AVAILABLE",
            "observations": 1,
            "candidate_observations": int(
                wallet_intelligence.get("candidate") is True
            ),
            "execution": False,
        })

        notice = wallet_intelligence.get("notice")
        if isinstance(notice, str) and notice:
            warnings.append({"source": "wallet", "warning": notice})

    if solana_intelligence is not None:
        if not isinstance(solana_intelligence, dict):
            raise ValueError("Solana intelligence must be an object.")

        warning = solana_intelligence.get("warning")
        sources.append({
            "source": "solana",
            "status": solana_intelligence.get("status", "AVAILABLE"),
            "observations": _evidence_count(
                solana_intelligence, "events_analyzed", "events"
            ),
            "wallet_activity_matches": _evidence_count(
                solana_intelligence, "wallet_activity_matches",
                "wallet_activity_matches"
            ),
            "read_only": solana_intelligence.get("read_only") is True,
            "execution": False,
        })
        if isinstance(warning, str) and warning:
            warnings.append({"source": "solana", "warning": warning})

    if evm_intelligence is not None:
        if not isinstance(evm_intelligence, list):
            raise ValueError("EVM intelligence must be a list.")

        chains = []
        candidates = 0
        for item in evm_intelligence:
            if not isinstance(item, dict):
                raise ValueError("Every EVM intelligence item must be an object.")

            chain = item.get("chain")
            if isinstance(chain, (str, int)) and not isinstance(chain, bool):
                chain = str(chain)
                if chain not in chains:
                    chains.append(chain)

            analysis = item.get("analysis")
            if isinstance(analysis, dict) and analysis.get("candidate") is True:
                candidates += 1

        sources.append({
            "source": "evm_legacy",
            "status": "AVAILABLE",
            "observations": len(evm_intelligence),
            "chains": chains,
            "candidate_observations": candidates,
            "execution": False,
        })

    if persisted_chain_analysis is not None:
        if not isinstance(persisted_chain_analysis, dict):
            raise ValueError("Persisted chain analysis must be an object.")

        warning = persisted_chain_analysis.get("source_warning")
        if not isinstance(warning, str) or not warning:
            warning = persisted_chain_analysis.get("warning")

        sources.append({
            "source": "persisted_chain_events",
            "status": persisted_chain_analysis.get("status", "AVAILABLE"),
            "chain": persisted_chain_analysis.get("chain"),
            "stream": persisted_chain_analysis.get("stream"),
            "observations": _evidence_count(
                persisted_chain_analysis, "events_analyzed", "events"
            ),
            "decoded_transfers": _evidence_count(
                persisted_chain_analysis, "decoded_transfers",
                "decoded_transfers"
            ),
            "decoded_swaps": _evidence_count(
                persisted_chain_analysis, "decoded_swaps", "decoded_swaps"
            ),
            "verified_swaps": _evidence_count(
                persisted_chain_analysis, "verified_swaps", "verified_swaps"
            ),
            "wallet_matches": _evidence_count(
                persisted_chain_analysis, "watched_wallet_matches",
                "watched_wallet_matches"
            ),
            "market_scores": _evidence_count(
                persisted_chain_analysis, "market_scores", "market_scores"
            ),
            "read_only": persisted_chain_analysis.get("read_only") is True,
            "execution": False,
            "transactions_submitted": False,
        })
        if isinstance(warning, str) and warning:
            warnings.append({
                "source": "persisted_chain_events",
                "warning": warning,
            })

    risk_flags = market_assessment.get("risk_flags", [])
    if not isinstance(risk_flags, list):
        risk_flags = []

    reasons = market_assessment.get("reasons", [])
    if not isinstance(reasons, list):
        reasons = []

    return {
        "schema_version": 1,
        "market_score": market_assessment.get("score"),
        "market_classification": market_assessment.get("classification"),
        "market_reasons": reasons,
        "risk_flags": risk_flags,
        "evidence_sources": sources,
        "source_warnings": warnings,
        "combined_score": None,
        "combined_classification": None,
        "execution": False,
        "execution_authorized": False,
        "trade_instruction": False,
    }
def analyze_market_setup(
    market,
    position=None,
    wallet_event=None,
    solana_events=None,
    evm_events=None,
    chain_event_request=None,
):
    """Run unified read-only market and multi-chain intelligence."""
    signal = score_market_signal(market)

    sizing = None
    if position is not None:
        if not isinstance(position, dict):
            raise ValueError("Position sizing inputs must be an object.")

        required = {
            "balance",
            "risk_percent",
            "entry_price",
            "stop_price",
        }
        allowed = required | {"max_notional"}

        if set(position) - allowed:
            raise ValueError("Position sizing contains unsupported fields.")
        if not required.issubset(position):
            raise ValueError("Position sizing is missing required fields.")

        sizing = calculate_position_size(
            balance=position["balance"],
            risk_percent=position["risk_percent"],
            entry_price=position["entry_price"],
            stop_price=position["stop_price"],
            max_notional=position.get("max_notional"),
        )

    wallet_intelligence = None
    if wallet_event is not None:
        if not isinstance(wallet_event, dict):
            raise ValueError("Wallet event must be an object.")
        wallet_intelligence = _run_existing_analyzer(
            "trading_analyze_wallet_event", wallet_event
        )

    solana_intelligence = None
    if solana_events is not None:
        if not isinstance(solana_events, (list, dict)):
            raise ValueError("Solana events must be a list or object.")
        solana_intelligence = _run_existing_analyzer(
            "trading_analyze_solana_wallet_events", solana_events
        )

    evm_intelligence = []
    if evm_events is not None:
        if not isinstance(evm_events, list):
            raise ValueError("EVM events must be a list.")

        supported_chains = {
            "ethereum", "eth", "1",
            "bsc", "bnb", "bnb_smart_chain", "56",
            "base", "8453",
        }

        for event in evm_events:
            if not isinstance(event, dict):
                raise ValueError("Every EVM event must be an object.")

            chain = event.get("chain", event.get("chain_id"))
            if chain is not None and str(chain).lower() not in supported_chains:
                raise ValueError("Unsupported EVM chain in event.")

            result = _run_existing_analyzer(
                "trading_analyze_wallet_event", event
            )
            evm_intelligence.append({
                "chain": chain,
                "analysis": result,
                "execution": False,
            })

    persisted_chain_analysis = None
    if chain_event_request is not None:
        if not isinstance(chain_event_request, dict):
            raise ValueError("Chain event request must be an object.")

        required = {"chain", "stream", "watchlist"}
        allowed = required | {
            "limit",
            "market_observations",
            "verify_swap_pools",
        }

        if set(chain_event_request) - allowed:
            raise ValueError("Chain event request contains unsupported fields.")
        if not required.issubset(chain_event_request):
            raise ValueError("Chain event request is missing required fields.")

        from integrations.trading_intelligence import pipeline

        persisted_chain_analysis = pipeline.analyze_chain_events(
            chain=chain_event_request["chain"],
            stream=chain_event_request["stream"],
            watchlist=chain_event_request["watchlist"],
            limit=chain_event_request.get("limit", 100),
            market_observations=chain_event_request.get(
                "market_observations"
            ),
            verify_swap_pools=chain_event_request.get(
                "verify_swap_pools", False
            ),
        )

    unified_signal_evidence = _build_unified_signal_evidence(
        signal, wallet_intelligence, solana_intelligence,
        evm_intelligence, persisted_chain_analysis,
    )
    return {
        "market_assessment": signal,
        "position_sizing": sizing,
        "wallet_intelligence": wallet_intelligence,
        "solana_intelligence": solana_intelligence,
        "evm_intelligence": evm_intelligence,
        "persisted_chain_analysis": persisted_chain_analysis,
        "unified_signal_evidence": unified_signal_evidence,
        "trade_instruction": False,
        "execution_authorized": False,
        "execution": False,
        "status": "ANALYSIS_ONLY",
    }
