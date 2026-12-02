import pytest

from integrations.trading_intelligence.engine import analyze_market_setup


MARKET = {
    "price": 105,
    "sma": 100,
    "momentum_pct": 3,
    "volume_ratio": 2.2,
    "liquidity_usd": 50000,
    "risk_flags": [],
}

POSITION = {
    "balance": 1000,
    "risk_percent": 1,
    "entry_price": 100,
    "stop_price": 95,
}


def test_combines_market_score_and_position_sizing():
    result = analyze_market_setup(MARKET, POSITION)

    assert result["market_assessment"]["score"] > 50
    assert result["position_sizing"]["execution"] is False
    assert result["trade_instruction"] is False
    assert result["execution_authorized"] is False
    assert result["execution"] is False
    assert result["status"] == "ANALYSIS_ONLY"


def test_market_assessment_can_run_without_position_sizing():
    result = analyze_market_setup(MARKET)

    assert result["market_assessment"]["classification"]
    assert result["position_sizing"] is None
    assert result["execution"] is False


def test_invalid_market_is_rejected():
    with pytest.raises(ValueError):
        analyze_market_setup({"price": float("nan")})


def test_invalid_position_object_is_rejected():
    with pytest.raises(ValueError):
        analyze_market_setup(MARKET, position="buy")


def test_missing_position_fields_are_rejected():
    with pytest.raises(ValueError):
        analyze_market_setup(MARKET, position={"balance": 1000})


def test_unsupported_position_fields_are_rejected():
    with pytest.raises(ValueError):
        analyze_market_setup(
            MARKET,
            position={**POSITION, "execute": True},
        )


def test_risk_limit_is_still_enforced():
    position = {**POSITION, "risk_percent": 6}

    with pytest.raises(ValueError):
        analyze_market_setup(MARKET, position)


def test_position_sizing_never_authorizes_execution():
    result = analyze_market_setup(MARKET, POSITION)

    assert result["execution_authorized"] is False
    assert result["trade_instruction"] is False
    assert result["position_sizing"]["execution"] is False


def test_integrated_wallet_event_analysis(monkeypatch):
    from integrations.trading_intelligence import tools as trading_tools

    monkeypatch.setattr(
        trading_tools,
        "trading_analyze_wallet_event",
        lambda event: {"wallet_event_received": event},
    )

    event = {"transaction": "test-event"}
    result = analyze_market_setup(MARKET, wallet_event=event)

    assert result["wallet_intelligence"] == {
        "wallet_event_received": event
    }
    assert result["execution"] is False
    assert result["execution_authorized"] is False


def test_integrated_solana_event_analysis(monkeypatch):
    from integrations.trading_intelligence import tools as trading_tools

    monkeypatch.setattr(
        trading_tools,
        "trading_analyze_solana_wallet_events",
        lambda events: {"solana_events_received": events},
    )

    events = [{"signature": "test-signature"}]
    result = analyze_market_setup(MARKET, solana_events=events)

    assert result["solana_intelligence"] == {
        "solana_events_received": events
    }
    assert result["execution"] is False
    assert result["trade_instruction"] is False


def test_integrated_wallet_event_requires_object():
    with pytest.raises(ValueError):
        analyze_market_setup(MARKET, wallet_event="not-an-object")


def test_integrated_solana_events_require_list_or_object():
    with pytest.raises(ValueError):
        analyze_market_setup(MARKET, solana_events="not-an-event-list")


def test_integrated_evm_event_analysis(monkeypatch):
    from integrations.trading_intelligence import engine

    captured = []
    monkeypatch.setattr(engine, "score_market_signal", lambda market: {"score": 1})
    monkeypatch.setattr(
        engine,
        "_run_existing_analyzer",
        lambda name, payload: captured.append((name, payload)) or {"read_only": True},
    )

    events = [
        {"chain": "ethereum", "tx_hash": "0xabc"},
        {"chain": "bsc", "tx_hash": "0xdef"},
        {"chain": "base", "tx_hash": "0x123"},
    ]
    result = engine.analyze_market_setup({}, evm_events=events)

    assert len(result["evm_intelligence"]) == 3
    assert [item["chain"] for item in result["evm_intelligence"]] == [
        "ethereum", "bsc", "base"
    ]
    assert len(captured) == 3
    assert all(name == "trading_analyze_wallet_event" for name, _ in captured)
    assert result["execution"] is False
    assert result["execution_authorized"] is False


def test_integrated_evm_events_reject_non_list(monkeypatch):
    import pytest
    from integrations.trading_intelligence import engine

    monkeypatch.setattr(engine, "score_market_signal", lambda market: {})
    with pytest.raises(ValueError, match="EVM events must be a list"):
        engine.analyze_market_setup({}, evm_events={"chain": "base"})


def test_integrated_evm_events_reject_non_object_entries(monkeypatch):
    import pytest
    from integrations.trading_intelligence import engine

    monkeypatch.setattr(engine, "score_market_signal", lambda market: {})
    with pytest.raises(ValueError, match="Every EVM event must be an object"):
        engine.analyze_market_setup({}, evm_events=["not-an-event"])


def test_integrated_evm_events_reject_unsupported_chain(monkeypatch):
    import pytest
    from integrations.trading_intelligence import engine

    monkeypatch.setattr(engine, "score_market_signal", lambda market: {})
    with pytest.raises(ValueError, match="Unsupported EVM chain"):
        engine.analyze_market_setup(
            {}, evm_events=[{"chain": "unsupported-chain"}]
        )


def test_persisted_chain_pipeline_is_called_directly(monkeypatch):
    from integrations.trading_intelligence import engine, pipeline

    captured = {}

    def fake_analyze_chain_events(**kwargs):
        captured.update(kwargs)
        return {
            "status": "ANALYZED",
            "read_only": True,
            "trade_instruction": False,
            "execution": False,
            "transactions_submitted": False,
        }

    monkeypatch.setattr(engine, "score_market_signal", lambda market: {"score": 1})
    monkeypatch.setattr(pipeline, "analyze_chain_events", fake_analyze_chain_events)

    request = {
        "chain": "base",
        "stream": "wallets",
        "watchlist": ["0x" + "a" * 40],
        "limit": 25,
        "verify_swap_pools": True,
    }

    result = engine.analyze_market_setup({}, chain_event_request=request)

    assert captured["chain"] == "base"
    assert captured["stream"] == "wallets"
    assert captured["watchlist"] == request["watchlist"]
    assert captured["limit"] == 25
    assert captured["verify_swap_pools"] is True
    assert result["persisted_chain_analysis"]["status"] == "ANALYZED"
    assert result["execution"] is False
    assert result["execution_authorized"] is False


def test_persisted_chain_request_rejects_unknown_fields(monkeypatch):
    import pytest
    from integrations.trading_intelligence import engine

    monkeypatch.setattr(engine, "score_market_signal", lambda market: {})
    request = {
        "chain": "base",
        "stream": "wallets",
        "watchlist": [],
        "execute": True,
    }

    with pytest.raises(ValueError, match="unsupported fields"):
        engine.analyze_market_setup({}, chain_event_request=request)


def test_persisted_chain_request_requires_core_fields(monkeypatch):
    import pytest
    from integrations.trading_intelligence import engine

    monkeypatch.setattr(engine, "score_market_signal", lambda market: {})

    with pytest.raises(ValueError, match="missing required fields"):
        engine.analyze_market_setup(
            {}, chain_event_request={"chain": "base", "stream": "wallets"}
        )
