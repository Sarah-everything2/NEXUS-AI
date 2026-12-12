"""Crypto Sentinel analysis engine. No trading or transaction execution."""
import math

from integrations.external_hub import emit_event


def _validated_percentage(value):
    """Normalize a percentage and reject booleans and non-finite values."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or not 0 <= number <= 100:
        return None
    return number


def analyze_launch(data):
    if not isinstance(data, dict):
        return {"status": "ERROR", "reason": "Expected a launch-data object."}

    scout = {
        "role": "Scout",
        "passed": bool(data.get("mint")) and bool(data.get("symbol"))
    }

    rug_checks = {
        "mint_authority_revoked": data.get("mint_authority_revoked") is True,
        "freeze_authority_revoked": data.get("freeze_authority_revoked") is True,
        "liquidity_locked_or_burned": data.get("liquidity_locked_or_burned") is True,
        "honeypot_check_passed": data.get("honeypot_check_passed") is True
    }
    rug = {"role": "Rug", "checks": rug_checks,
           "passed": all(rug_checks.values())}

    bundle_checks = {
        "top_holder_concentration_pct": _validated_percentage(
            data.get("top_holder_concentration_pct")
        ),
        "bundled_supply_pct": _validated_percentage(
            data.get("bundled_supply_pct")
        ),
        "sniper_supply_pct": _validated_percentage(
            data.get("sniper_supply_pct")
        ),
    }
    bundle_passed = (
        all(value is not None for value in bundle_checks.values())
        and bundle_checks["top_holder_concentration_pct"] <= 20
        and bundle_checks["bundled_supply_pct"] <= 15
        and bundle_checks["sniper_supply_pct"] <= 10
    )
    bundle = {"role": "Bundle", "checks": bundle_checks,
              "passed": bundle_passed}

    whale_count = data.get("verified_smart_wallet_count")
    whales = {"role": "Whales",
              "passed": isinstance(whale_count, int) and whale_count >= 2}

    heat = {
        "role": "Heat",
        "passed": data.get("organic_volume_verified") is True
                  and data.get("recent_activity_verified") is True
    }

    gates = {
        "safety": rug["passed"],
        "distribution": bundle["passed"],
        "participation": whales["passed"],
        "market_activity": heat["passed"]
    }

    # Chief requires all four gates. Missing evidence is a failed gate.
    decision = "REVIEW" if all(gates.values()) and scout["passed"] else "REJECT_OR_INSUFFICIENT_DATA"

    result = {
        "status": "ANALYZED",
        "symbol": data.get("symbol"),
        "roles": {
            "Scout": scout,
            "Rug": rug,
            "Bundle": bundle,
            "Whales": whales,
            "Heat": heat,
            "Chief": {"decision": decision, "gates": gates},
            "Exit": {
                "monitoring_required": True,
                "exit_triggers_configured": False
            }
        },
        "execution": False,
        "reason": "REVIEW is not a buy signal. Independent verification and transaction controls remain required."
    }
    emit_event("crypto_sentinel.analysis", {
        "symbol": result["symbol"], "decision": decision, "gates": gates
    })
    return result
