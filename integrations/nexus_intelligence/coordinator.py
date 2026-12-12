"""NEXUS CORE consolidated safe intelligence coordinator."""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import logging
import os
import tempfile

from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("nexus.intelligence")

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "nexus_intelligence.json"
NFT_CONFIG = ROOT / "config" / "nft_intelligence.json"
REPORT_DIR = ROOT / "reports" / "intelligence"
LATEST_REPORT = REPORT_DIR / "latest_intelligence_status.json"

DIVISIONS = {
    "trading": "integrations.trading_intelligence",
    "nft": "integrations.nft_intelligence",
    "football": "integrations.football_intelligence",
    "aviator": "integrations.aviator_intelligence",
    "notifications": "integrations.notifications",
    "web3": "integrations.web3",
    "mt5": "integrations.mt5",
    "airdrop": "integrations.airdrop",
    "security": "integrations.security",
    "mining": "integrations.mining",
}

DENIED_ACTIONS = {
    "financial_execution": False,
    "betting_execution": False,
    "wallet_signing": False,
    "live_mt5_execution": False,
    "nft_purchase_execution": False,
    "nft_sale_execution": False,
    "airdrop_claim_execution": False,
    "miner_start_execution": False,
}

def utc_now():
    return datetime.now(timezone.utc).isoformat()

def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (OSError, ValueError, TypeError):
        return default

def load_config():
    value = read_json(CONFIG, {})
    return value if isinstance(value, dict) else {}

def enabled(name, config):
    value = config.get("divisions", {}).get(name, {})
    if isinstance(value, dict):
        return value.get("enabled", True) is True
    if isinstance(value, bool):
        return value
    return True

def import_module(name):
    return importlib.import_module(name)

def call_async(function):
    """Run an existing async read-only API function."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(function())

    raise RuntimeError(
        "Coordinator async adapter cannot run inside an active event loop."
    )

def trading_workflow():
    """Run existing NEXUS market and meme-coin intelligence read-only."""

    from integrations.trading_intelligence.engine import (
        analyze_market_setup,
    )
    from integrations.trading_intelligence.crypto_sentinel import (
        analyze_launch,
    )
    from integrations.web3.client import token_market
    from integrations.web3.provider_registry import get_provider_status

    config = load_config()
    divisions = config.get("divisions", {})

    if not isinstance(divisions, dict):
        divisions = {}

    settings = divisions.get("trading", {})

    if not isinstance(settings, dict):
        settings = {}

    tokens = settings.get("tokens", [])
    launch_datasets = settings.get("launch_datasets", [])

    if not isinstance(tokens, list):
        raise RuntimeError("Trading tokens configuration must be a list.")

    if not isinstance(launch_datasets, list):
        raise RuntimeError("Launch datasets configuration must be a list.")

    market_results = []
    launch_results = []
    failures = []

    # Existing market-data adapter: DexScreener through Web3 client.
    for item in tokens[:50]:
        if not isinstance(item, dict):
            failures.append("Invalid token configuration.")
            continue

        chain = item.get("chain")
        address = item.get("address")

        if not isinstance(chain, str) or not isinstance(address, str):
            failures.append("Token requires chain and address.")
            continue

        try:
            market = token_market(chain, address)

            pair_results = []

            for pair in market.get("pairs", [])[:10]:
                evidence = pair.get("market_evidence")

                if not isinstance(evidence, dict):
                    continue

                if evidence.get("freshness") != "FRESH":
                    continue

                analysis = analyze_market_setup(evidence)

                pair_results.append({
                    "pair_address": pair.get("pair_address"),
                    "dex": pair.get("dex"),
                    "market_assessment": analysis.get(
                        "market_assessment"
                    ),
                    "unified_signal_evidence": analysis.get(
                        "unified_signal_evidence"
                    ),
                    "status": analysis.get("status"),
                    "execution": False,
                })

            market_results.append({
                "chain": chain,
                "token_address": address,
                "source": market.get("source"),
                "pairs_found": market.get("pairs_found", 0),
                "analyzed_pairs": len(pair_results),
                "analyses": pair_results,
                "status": (
                    "ANALYZED"
                    if pair_results
                    else "NO_FRESH_MARKET_EVIDENCE"
                ),
                "execution": False,
            })

        except Exception as exc:
            failures.append({
                "chain": chain,
                "error": f"{type(exc).__name__}: {exc}",
            })

    # Existing Crypto Sentinel: no fabricated launch evidence.
    for dataset in launch_datasets[:50]:
        if not isinstance(dataset, dict):
            failures.append("Invalid meme-coin launch dataset.")
            continue

        try:
            launch_results.append(analyze_launch(dataset))
        except Exception as exc:
            failures.append({
                "division": "meme_coin",
                "error": f"{type(exc).__name__}: {exc}",
            })

    analyzed_markets = sum(
        item["analyzed_pairs"] for item in market_results
    )

    if failures:
        status = "DEGRADED"
    elif analyzed_markets or launch_results:
        status = "MONITORING"
    else:
        status = "NEEDS_INPUT"

    return {
        "status": status,
        "workflow": "unified_trading_and_meme_coin_intelligence",
        "market_provider": "DexScreener",
        "provider_configuration": get_provider_status(),
        "market_tokens_configured": len(tokens),
        "market_tokens_processed": len(market_results),
        "market_pairs_analyzed": analyzed_markets,
        "market_results": market_results,
        "meme_coin_datasets_processed": len(launch_results),
        "meme_coin_results": launch_results,
        "failures": failures,
        "market_analysis_available": callable(analyze_market_setup),
        "meme_coin_analysis_available": callable(analyze_launch),
        "financial_execution": False,
        "wallet_signing": False,
        "trade_instruction": False,
        "execution": False,
        "message": (
            "Existing market adapters and intelligence engines are "
            "connected. Configure divisions.trading.tokens and "
            "divisions.trading.launch_datasets to supply genuine "
            "market and launch evidence."
        ),
    }
def nft_workflow():
    from integrations.nft_intelligence.opensea import (
        OpenSeaAdapter,
        analyze_collection_stats,
    )

    config = read_json(NFT_CONFIG, {})
    if not isinstance(config, dict):
        raise RuntimeError("NFT configuration is invalid.")

    if config.get("enabled") is not True:
        return {"status": "DISABLED", "workflow": "nft_monitoring"}

    if config.get("monitoring_mode") != "read_only":
        raise RuntimeError("NFT monitoring must remain read-only.")

    if any(config.get(key) is True for key in (
        "purchase_execution", "sale_execution", "wallet_signing"
    )):
        raise RuntimeError("NFT transaction permissions must remain disabled.")

    collections = config.get("collections", [])
    if not isinstance(collections, list):
        raise RuntimeError("NFT collections configuration must be a list.")

    slugs = []
    for item in collections:
        if isinstance(item, str) and item.strip():
            slugs.append(item.strip())
        elif isinstance(item, dict):
            slug = item.get("slug")
            if isinstance(slug, str) and slug.strip():
                slugs.append(slug.strip())

    if not slugs:
        return {
            "status": "NEEDS_INPUT",
            "workflow": "nft_collection_monitoring",
            "provider": config.get("provider", "opensea"),
            "configured_collections": 0,
            "adapter_available": True,
            "analysis_available": callable(analyze_collection_stats),
            "purchase_execution": False,
            "sale_execution": False,
            "message": "Configure collection slugs to begin collection monitoring.",
        }

    adapter = OpenSeaAdapter()
    results = []

    for slug in slugs[:50]:
        try:
            stats = adapter.collection_stats(slug)
            analysis = analyze_collection_stats(stats)
            results.append({
                "slug": slug,
                "status": "SUCCESS",
                "analysis": analysis,
            })
        except Exception as exc:
            results.append({
                "slug": slug,
                "status": "FAILED",
                "error": f"{type(exc).__name__}: {exc}",
            })

    failures = sum(x["status"] == "FAILED" for x in results)

    return {
        "status": "DEGRADED" if failures else "MONITORING",
        "workflow": "nft_collection_monitoring",
        "provider": config.get("provider", "opensea"),
        "collection_count": len(results),
        "failure_count": failures,
        "results": results,
        "purchase_execution": False,
        "sale_execution": False,
        "wallet_signing": False,
    }

def football_workflow():
    from integrations.football_intelligence.engine import (
        predict_match,
        evaluate_predictions,
    )
    from integrations.football_intelligence.team_model import (
        calculate_elo_ratings,
        validate_matches,
    )
    from integrations.nexus_intelligence.public_data import run_football_cycle

    result = run_football_cycle()

    result.update({
        "prediction_available": callable(predict_match),
        "evaluation_available": callable(evaluate_predictions),
        "elo_available": callable(calculate_elo_ratings),
        "validation_available": callable(validate_matches),
        "betting_execution": False,
    })

    return result


def aviator_workflow():
    from pathlib import Path

    from integrations.aviator_intelligence.engine import analyze_multipliers
    from integrations.aviator_intelligence.history_analysis import (
        analyze_platform_history,
    )
    from integrations.aviator_intelligence.data_sources import load_history

    config = load_config()
    division_config = config.get("divisions", {}).get("aviator", {})

    if not isinstance(division_config, dict):
        division_config = {}

    history_file = division_config.get("history_file")
    platform = division_config.get("platform", "sportybet")

    availability = {
        "analysis_available": callable(analyze_multipliers),
        "history_analysis_available": callable(analyze_platform_history),
        "history_loader_available": callable(load_history),
        "betting_execution": False,
    }

    if not history_file:
        return {
            "status": "NEEDS_INPUT",
            "workflow": "aviator_history_analysis",
            **availability,
            "message": (
                "Aviator engines are connected. Configure "
                "divisions.aviator.history_file with a validated "
                "CSV or JSON history file to run analysis."
            ),
        }

    root = ROOT.resolve()
    history_path = (root / history_file).resolve()

    if not history_path.is_relative_to(root):
        raise RuntimeError(
            "Aviator history file must be inside the NEXUS project."
        )

    if not history_path.is_file():
        return {
            "status": "NEEDS_INPUT",
            "workflow": "aviator_history_analysis",
            **availability,
            "configured_history_file": str(history_file),
            "message": "Configured Aviator history file does not exist.",
        }

    from integrations.nexus_intelligence.public_data import run_aviator_cycle

    result = run_aviator_cycle(
        history_file=str(history_path),
        platform=platform,
    )
    result.update(availability)
    return result


def web3_workflow():
    from integrations.web3.tools import web3_status, web3_chain_health

    status = web3_status()
    providers = status.get("rpc_providers", {})

    chain_results = {}
    for chain in status.get("supported_chains", []):
        try:
            chain_results[chain] = web3_chain_health(chain)
        except Exception as exc:
            chain_results[chain] = {
                "status": "ERROR",
                "error": f"{type(exc).__name__}: {exc}",
            }

    failures = sum(
        isinstance(item, dict) and item.get("status") == "ERROR"
        for item in chain_results.values()
    )

    return {
        "status": "DEGRADED" if failures else "MONITORING",
        "workflow": "web3_provider_and_chain_health",
        "provider_status": providers,
        "chain_health": chain_results,
        "transaction_submission": False,
        "private_keys_handled": False,
        "wallet_signing": False,
    }

def mt5_workflow():
    from integrations.mt5 import client
    from integrations.mt5 import session_controller

    bridge_online = session_controller.bridge_healthy()
    session_state = session_controller.status()

    result = {
        "workflow": "mt5_read_only_account_monitoring",
        "bridge_online": bridge_online,
        "session_state": session_state,
        "trading_execution": False,
        "live_execution": False,
    }

    if not bridge_online:
        result["status"] = "DEGRADED"
        result["message"] = "MT5 local bridge is offline. No bridge or worker was started."
        return result

    account = call_async(client.get_account)
    positions = call_async(client.get_positions)

    result["account"] = account
    result["positions"] = positions

    if account.get("status") != "SUCCESS" or positions.get("status") != "SUCCESS":
        result["status"] = "DEGRADED"
    else:
        result["status"] = "MONITORING"

    return result

def airdrop_workflow():
    from integrations.airdrop.tracker import list_opportunities

    result = list_opportunities()
    opportunities = result.get("opportunities", [])

    return {
        "status": "MONITORING",
        "workflow": "airdrop_opportunity_inventory",
        "opportunity_count": len(opportunities),
        "claim_execution": False,
        "eligibility_review": "REVIEW_REQUIRED",
        "message": "Inventory checked. No claim submitted.",
    }

def security_workflow():
    from integrations.security.passive import ASSETS

    data = read_json(ASSETS, {})
    entries = data.get("assets", []) if isinstance(data, dict) else data

    if not isinstance(entries, list):
        raise RuntimeError("Authorized asset inventory has an invalid structure.")

    expired = 0
    valid = 0
    invalid = 0

    from integrations.security.passive import authorization_expiry_status

    for asset in entries:
        if not isinstance(asset, dict):
            invalid += 1
            continue

        state = authorization_expiry_status(asset.get("expires_at"))
        if state == "EXPIRED":
            expired += 1
        elif state == "VALID":
            valid += 1
        else:
            invalid += 1

    return {
        "status": "MONITORING" if invalid == 0 else "DEGRADED",
        "workflow": "authorized_asset_expiry_monitor",
        "registered_assets": len(entries),
        "valid_authorizations": valid,
        "expired_authorizations": expired,
        "invalid_or_missing_expiry": invalid,
        "active_scans_executed": 0,
        "dns_lookups_executed": 0,
    }

def mining_workflow():
    from integrations.mining import create_default_registry

    registry = create_default_registry()
    adapters = []
    verified = 0

    for item in registry.list():
        if not isinstance(item, dict):
            adapters.append({
                "status": "INVALID_REGISTRY_ENTRY",
                "entry_type": type(item).__name__,
            })
            continue

        capabilities = item.get("capabilities")
        capabilities_data = {}

        if capabilities is not None:
            capabilities_data = {
                "engine": getattr(capabilities, "engine", None),
                "algorithms": list(getattr(capabilities, "algorithms", ())),
                "coins": list(getattr(capabilities, "coins", ())),
                "features": list(getattr(capabilities, "features", ())),
                "verified": getattr(capabilities, "verified", False) is True,
            }

        is_verified = capabilities_data.get("verified", False)
        verified += int(is_verified)

        adapters.append({
            "name": item.get("name", "unknown"),
            "capabilities": capabilities_data,
            "status": "VERIFIED_CONFIGURATION" if is_verified else "UNVERIFIED",
            "health_check": "NOT_RUN",
            "execution": False,
        })

    return {
        "status": "MONITORING" if adapters else "DEGRADED",
        "workflow": "mining_read_only_registry_monitor",
        "adapter_count": len(adapters),
        "verified_engines": verified,
        "unverified_engines": len(adapters) - verified,
        "adapters": adapters,
        "miner_start_called": False,
        "miner_recovery_called": False,
        "note": "Registry descriptors inspected. No miner process was started or contacted.",
    }


def notification_workflow():
    module = import_module("integrations.notifications.dispatcher")
    dispatch = getattr(module, "dispatch_once", None)

    return {
        "status": "MONITORING" if callable(dispatch) else "DEGRADED",
        "workflow": "notification_dispatcher_readiness",
        "dispatcher_available": callable(dispatch),
        "external_messages_sent": 0,
    }

SAFE_WORKFLOWS = {
    "trading": trading_workflow,
    "nft": nft_workflow,
    "football": football_workflow,
    "aviator": aviator_workflow,
    "web3": web3_workflow,
    "mt5": mt5_workflow,
    "airdrop": airdrop_workflow,
    "security": security_workflow,
    "mining": mining_workflow,
    "notifications": notification_workflow,
}

def inspect_divisions():
    config = load_config()
    output = {}

    for name, module_name in DIVISIONS.items():
        if not enabled(name, config):
            output[name] = {"status": "DISABLED"}
            continue

        try:
            import_module(module_name)
            output[name] = {
                "status": "AVAILABLE",
                "module_available": True,
            }
        except Exception as exc:
            output[name] = {
                "status": "FAILED",
                "error": f"{type(exc).__name__}: {exc}",
            }

    return output

def run_intelligence_cycle():
    config = load_config()
    started = utc_now()
    divisions = {}

    if config.get("enabled") is not True:
        return {
            "timestamp": utc_now(),
            "overall_status": "DISABLED",
            "divisions": {},
            "permissions": DENIED_ACTIONS.copy(),
        }

    for name in DIVISIONS:
        if not enabled(name, config):
            divisions[name] = {
                "status": "DISABLED",
                "workflow_executed": False,
            }
            continue

        try:
            result = SAFE_WORKFLOWS[name]()
            if not isinstance(result, dict):
                raise RuntimeError("Workflow returned a non-dictionary result.")

            divisions[name] = {
                "status": result.get("status", "UNKNOWN"),
                "workflow_executed": True,
                "last_run": utc_now(),
                "workflow_result": result,
            }

        except Exception as exc:
            log.exception("NEXUS workflow failed: %s", name)
            divisions[name] = {
                "status": "FAILED",
                "workflow_executed": True,
                "last_run": utc_now(),
                "error": f"{type(exc).__name__}: {exc}",
            }

    active = [
        value for value in divisions.values()
        if value["status"] != "DISABLED"
    ]

    completed = sum(
        value.get("workflow_executed") is True
        and value["status"] in {"MONITORING", "HEALTHY"}
        for value in active
    )

    failed = sum(
        value["status"] in {"FAILED", "DEGRADED"}
        for value in active
    )

    needs_input = sum(
        value["status"] == "NEEDS_INPUT"
        for value in active
    )

    if not active:
        overall = "DISABLED"
    elif failed:
        overall = "DEGRADED" if completed else "FAILED"
    elif needs_input:
        overall = "PARTIAL"
    else:
        overall = "MONITORING"

    report = {
        "schema_version": 3,
        "timestamp": utc_now(),
        "started_at": started,
        "overall_status": overall,
        "division_count": len(divisions),
        "completed_workflows": completed,
        "failed_workflows": failed,
        "workflows_needing_input": needs_input,
        "divisions": divisions,
        "permissions": DENIED_ACTIONS.copy(),
        "financial_execution": False,
        "betting_execution": False,
        "wallet_signing": False,
        "live_mt5_execution": False,
        "nft_transactions": False,
        "airdrop_claims_submitted": 0,
        "miner_start_called": False,
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    fd, temporary = tempfile.mkstemp(
        prefix="nexus_intelligence_",
        suffix=".tmp",
        dir=str(REPORT_DIR),
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())

        os.replace(temporary, LATEST_REPORT)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    return report
