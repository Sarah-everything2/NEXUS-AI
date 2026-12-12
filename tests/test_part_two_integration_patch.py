import pytest

from core import scheduler as scheduler_module
from integrations.trading_intelligence import crypto_sentinel


def test_notification_scheduler_registers_one_bounded_job(monkeypatch):
    calls = []
    monkeypatch.setattr(
        scheduler_module.scheduler, "get_job", lambda job_id: None
    )
    monkeypatch.setattr(
        scheduler_module.scheduler,
        "add_job",
        lambda func, trigger, **kwargs: calls.append((func, trigger, kwargs)),
    )

    scheduler_module.schedule_notification_dispatch(1)

    assert len(calls) == 1
    func, trigger, options = calls[0]
    assert func is scheduler_module._run_notification_dispatch
    assert trigger == "interval"
    assert options["id"] == "nexus_notification_dispatch"
    assert options["seconds"] == 5
    assert options["max_instances"] == 1
    assert options["coalesce"] is True


def test_notification_scheduler_does_not_register_duplicate(monkeypatch):
    calls = []
    monkeypatch.setattr(
        scheduler_module.scheduler, "get_job", lambda job_id: object()
    )
    monkeypatch.setattr(
        scheduler_module.scheduler,
        "add_job",
        lambda *args, **kwargs: calls.append(args),
    )

    scheduler_module.schedule_notification_dispatch()

    assert calls == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("top_holder_concentration_pct", float("nan")),
        ("top_holder_concentration_pct", float("inf")),
        ("top_holder_concentration_pct", -1),
        ("top_holder_concentration_pct", 101),
        ("top_holder_concentration_pct", True),
        ("bundled_supply_pct", float("nan")),
        ("bundled_supply_pct", float("-inf")),
        ("sniper_supply_pct", -0.1),
        ("sniper_supply_pct", 100.1),
    ],
)
def test_crypto_sentinel_rejects_invalid_percentages(monkeypatch, field, value):
    monkeypatch.setattr(crypto_sentinel, "emit_event", lambda *args: None)
    data = {
        "mint": "test-mint",
        "symbol": "TEST",
        "mint_authority_revoked": True,
        "freeze_authority_revoked": True,
        "liquidity_locked_or_burned": True,
        "honeypot_check_passed": True,
        "top_holder_concentration_pct": 10,
        "bundled_supply_pct": 10,
        "sniper_supply_pct": 5,
        "verified_smart_wallet_count": 2,
        "organic_volume_verified": True,
        "recent_activity_verified": True,
    }
    data[field] = value

    result = crypto_sentinel.analyze_launch(data)

    assert result["roles"]["Bundle"]["passed"] is False
    assert result["roles"]["Chief"]["decision"] == "REJECT_OR_INSUFFICIENT_DATA"
    assert result["execution"] is False


def test_crypto_sentinel_accepts_valid_numeric_percentage_strings(monkeypatch):
    monkeypatch.setattr(crypto_sentinel, "emit_event", lambda *args: None)
    result = crypto_sentinel.analyze_launch({
        "mint": "test-mint",
        "symbol": "TEST",
        "mint_authority_revoked": True,
        "freeze_authority_revoked": True,
        "liquidity_locked_or_burned": True,
        "honeypot_check_passed": True,
        "top_holder_concentration_pct": "10",
        "bundled_supply_pct": "12",
        "sniper_supply_pct": "5",
        "verified_smart_wallet_count": 2,
        "organic_volume_verified": True,
        "recent_activity_verified": True,
    })

    assert result["roles"]["Bundle"]["passed"] is True
    assert result["roles"]["Chief"]["decision"] == "REVIEW"
    assert result["execution"] is False
