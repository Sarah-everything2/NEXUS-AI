"""Independent, deny-by-default authorization gate for NEXUS wallet execution.

This module authorizes a narrowly scoped transaction intent. It does not sign,
broadcast, choose assets, or trust an agent-provided risk decision.
"""
from __future__ import annotations

import json
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping

_ROOT = Path(__file__).resolve().parents[2]
_POLICY_PATH = _ROOT / "config" / "autonomy_policy.json"
_AUTH_PATH = _ROOT / "config" / "wallet_execution_authorizations.json"
_SUPPORTED_CHAINS = {"ethereum", "bnb", "base", "solana"}


class ExecutionAuthorizationError(PermissionError):
    """Raised when any mandatory execution authorization check fails."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExecutionAuthorizationError(f"Required policy unavailable: {path.name}") from exc
    if not isinstance(value, dict):
        raise ExecutionAuthorizationError(f"Invalid policy document: {path.name}")
    return value


def _decimal(value: Any, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ExecutionAuthorizationError(f"Invalid {field}") from exc
    if not result.is_finite() or result < 0:
        raise ExecutionAuthorizationError(f"Invalid {field}")
    return result


def authorize_transaction(
    *,
    wallet_id: str,
    chain: str,
    asset: str,
    venue: str,
    notional_usd: Any,
    daily_loss_usd: Any,
    total_exposure_usd: Any,
    slippage_bps: int,
    simulation_passed: bool,
    chain_id_verified: bool,
    emergency_stop_active: bool | None = None,
) -> dict[str, Any]:
    """Return a minimal authorization receipt or fail closed.

    The authorization file must contain an exact wallet/chain/asset/venue match.
    Risk values are rechecked against hard limits stored separately from agents.
    """
    if not all(isinstance(x, str) and x.strip() for x in (wallet_id, chain, asset, venue)):
        raise ExecutionAuthorizationError("Wallet, chain, asset and venue are required")
    chain = chain.strip().lower()
    if chain not in _SUPPORTED_CHAINS:
        raise ExecutionAuthorizationError("Unsupported chain")
    if isinstance(slippage_bps, bool) or not isinstance(slippage_bps, int) or slippage_bps < 0:
        raise ExecutionAuthorizationError("Invalid slippage")
    if not isinstance(simulation_passed, bool) or not isinstance(chain_id_verified, bool):
        raise ExecutionAuthorizationError("Verification flags must be boolean")
    if type(emergency_stop_active) is not bool:
        raise ExecutionAuthorizationError(
            "An explicit Boolean emergency-stop state is required"
        )

    autonomy = _read_json(_POLICY_PATH)
    if autonomy.get("safety", {}).get("automatic_financial_actions") is not True:
        raise ExecutionAuthorizationError("Automatic financial actions are disabled")
    if autonomy.get("safety", {}).get("preserve_emergency_stop") is not True:
        raise ExecutionAuthorizationError("Emergency-stop protection is not enforced")
    if autonomy.get("safety", {}).get("require_emergency_stop_check") is not True:
        raise ExecutionAuthorizationError("Emergency-stop check is not required")

    config = _read_json(_AUTH_PATH)
    limits = config.get("limits")
    entries = config.get("authorizations")
    if config.get("enabled") is not True or config.get("emergency_stop") is not False:
        raise ExecutionAuthorizationError("Wallet execution is disarmed")
    if emergency_stop_active:
        raise ExecutionAuthorizationError("Emergency stop is active")
    if not isinstance(limits, Mapping) or not isinstance(entries, list):
        raise ExecutionAuthorizationError("Malformed execution authorization policy")

    match = next((
        item for item in entries
        if isinstance(item, Mapping)
        and item.get("enabled") is True
        and item.get("wallet_id") == wallet_id
        and str(item.get("chain", "")).lower() == chain
        and str(item.get("asset", "")).lower() == asset.lower()
        and str(item.get("venue", "")).lower() == venue.lower()
    ), None)
    if match is None:
        raise ExecutionAuthorizationError("No exact wallet/chain/asset/venue authorization")

    notional = _decimal(notional_usd, "notional")
    daily_loss = _decimal(daily_loss_usd, "daily loss")
    exposure = _decimal(total_exposure_usd, "total exposure")
    max_position = _decimal(limits.get("max_position_notional_usd"), "position limit")
    max_daily_loss = _decimal(limits.get("max_daily_loss_usd"), "daily loss limit")
    max_exposure = _decimal(limits.get("max_total_exposure_usd"), "exposure limit")
    max_slippage = limits.get("max_slippage_bps")

    if max_position <= 0 or max_daily_loss <= 0 or max_exposure <= 0:
        raise ExecutionAuthorizationError("Positive hard risk limits are not configured")
    if notional <= 0 or notional > max_position:
        raise ExecutionAuthorizationError("Position notional exceeds configured limit")
    if daily_loss >= max_daily_loss:
        raise ExecutionAuthorizationError("Daily loss limit reached")
    if exposure + notional > max_exposure:
        raise ExecutionAuthorizationError("Total exposure limit would be exceeded")
    if isinstance(max_slippage, bool) or not isinstance(max_slippage, int) or slippage_bps > max_slippage:
        raise ExecutionAuthorizationError("Slippage exceeds configured limit")
    if limits.get("require_simulation") is True and not simulation_passed:
        raise ExecutionAuthorizationError("Transaction simulation did not pass")
    if limits.get("require_verified_chain_id") is True and not chain_id_verified:
        raise ExecutionAuthorizationError("Chain ID was not independently verified")

    # Receipt deliberately excludes private keys, transaction payloads and secrets.
    return {
        "authorized": True,
        "wallet_id": wallet_id,
        "chain": chain,
        "asset": asset,
        "venue": venue,
        "notional_usd": str(notional),
        "policy_version": config.get("version"),
        "execution": "NOT_SUBMITTED",
    }


def disarm_execution(reason: str) -> None:
    """Persist the global emergency stop. This operation only tightens policy."""
    if not isinstance(reason, str) or not reason.strip():
        reason = "unspecified safety failure"
    config = _read_json(_AUTH_PATH)
    config["enabled"] = False
    config["emergency_stop"] = True
    config["last_disarm_reason"] = reason[:240]
    _AUTH_PATH.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
