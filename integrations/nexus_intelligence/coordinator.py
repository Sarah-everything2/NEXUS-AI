
"""NEXUS shared intelligence coordination layer.

Coordinates existing divisions without assuming their APIs or
granting authority to execute financial transactions.
"""

from __future__ import annotations

import importlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("nexus.intelligence")

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "nexus_intelligence.json"
REPORTS = ROOT / "reports" / "intelligence"

DIVISIONS = {
    "trading": "integrations.trading_intelligence",
    "football": "integrations.football_intelligence",
    "aviator": "integrations.aviator_intelligence",
    "notifications": "integrations.notifications",
    "web3": "integrations.web3",
    "mt5": "integrations.mt5",
}

def load_config():
    if not CONFIG.exists():
        return {"enabled": True, "divisions": {}}

    data = json.loads(CONFIG.read_text(encoding="utf-8"))

    if not isinstance(data, dict):
        raise ValueError("NEXUS intelligence configuration must be an object.")

    return data


def inspect_divisions():
    config = load_config()
    configured = config.get("divisions", {})
    results = {}

    for name, module_name in DIVISIONS.items():
        enabled = configured.get(name, {}).get("enabled", True)

        if not enabled:
            results[name] = {"status": "DISABLED"}
            continue

        try:
            module = importlib.import_module(module_name)
            results[name] = {
                "status": "AVAILABLE",
                "module": module.__name__,
            }
        except Exception as exc:
            log.exception("Division import failed: %s", name)
            results[name] = {
                "status": "UNAVAILABLE",
                "error_type": type(exc).__name__,
            }

    return results


def run_intelligence_cycle():
    """Produce an auditable division-health and readiness report.

    This deliberately does not call trading, wallet-signing,
    betting, mining-start, or publication execution functions.
    """

    REPORTS.mkdir(parents=True, exist_ok=True)

    result = {
        "status": "COMPLETED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "execution_enabled": False,
        "financial_execution": False,
        "betting_execution": False,
        "wallet_signing": False,
        "divisions": inspect_divisions(),
    }

    destination = REPORTS / "latest_intelligence_status.json"
    temporary = destination.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(result, indent=2),
        encoding="utf-8",
    )
    os.replace(temporary, destination)

    return result
