"""Crypto Sentinel analysis engine. No trading or transaction execution."""
from integrations.external_hub import emit_event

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
        "top_holder_concentration_pct": data.get("top_holder_concentration_pct"),
        "bundled_supply_pct": data.get("bundled_supply_pct"),
        "sniper_supply_pct": data.get("sniper_supply_pct")
    }
    try:
        bundle_passed = all(
            value is not None and 0 <= float(value) <= 100
            for value in bundle_checks.values()
        ) and float(bundle_checks["top_holder_concentration_pct"]) <= 20 \
          and float(bundle_checks["bundled_supply_pct"]) <= 15 \
          and float(bundle_checks["sniper_supply_pct"]) <= 10
    except (ValueError, TypeError):
        bundle_passed = False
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
