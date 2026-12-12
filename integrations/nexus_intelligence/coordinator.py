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
    "self_improvement": "integrations.self_improvement",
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
    """Read-only MT5 assessment monitoring; never starts trading workers."""
    from integrations.mt5 import client
    from integrations.mt5 import session_controller

    config = read_json(CONFIG, {})
    divisions = config.get("divisions", {}) if isinstance(config, dict) else {}
    settings = divisions.get("mt5", {}) if isinstance(divisions, dict) else {}

    result = {
        "workflow": "mt5_read_only_account_monitoring",
        "trading_execution": False,
        "live_execution": False,
        "worker_start_called": False,
        "session_start_called": False,
        "assessment_account": settings.get("assessment_account") is True,
        "monitoring_only": settings.get("monitoring_only") is True,
        "bridge_auto_started": False,
    }

    if settings.get("enabled") is not True:
        result.update({
            "status": "DISABLED",
            "message": "MT5 division is disabled in NEXUS configuration.",
        })
        return result

    if not result["assessment_account"] or not result["monitoring_only"]:
        result.update({
            "status": "BLOCKED",
            "message": "Automatic MT5 monitoring requires assessment_account and monitoring_only.",
        })
        return result

    bridge_online = session_controller.bridge_healthy()

    if not bridge_online:
        emergency_file = getattr(session_controller, "EMERGENCY_STOP", None)
        emergency_active = bool(emergency_file and emergency_file.exists())

        if emergency_active:
            result.update({
                "status": "DEGRADED",
                "message": "MT5 emergency stop is active. API startup was not attempted.",
            })
            return result

        if settings.get("auto_start_read_only_bridge") is True:
            try:
                session_controller.start_bridge_server()
                result["bridge_auto_started"] = True
                bridge_online = session_controller.bridge_healthy()
            except Exception as exc:
                result.update({
                    "status": "DEGRADED",
                    "message": "Read-only MT5 API startup failed.",
                    "startup_error": f"{type(exc).__name__}: {exc}",
                    "bridge_online": False,
                })
                return result

    result["bridge_online"] = bridge_online

    try:
        result["session_state"] = session_controller.status()
    except Exception as exc:
        result["session_state_error"] = f"{type(exc).__name__}: {exc}"

    if not bridge_online:
        result.update({
            "status": "DEGRADED",
            "message": "MT5 API is offline. No trading session or worker was started.",
        })
        return result

    try:
        account = call_async(client.get_account)
        positions = call_async(client.get_positions)

        result["account"] = account
        result["positions"] = positions

        if (
            not isinstance(account, dict)
            or not isinstance(positions, dict)
            or account.get("status") != "SUCCESS"
            or positions.get("status") != "SUCCESS"
        ):
            result.update({
                "status": "DEGRADED",
                "message": "MT5 API is online, but account or position retrieval failed.",
            })
        else:
            result.update({
                "status": "MONITORING",
                "message": "Assessment account and positions retrieved in read-only mode.",
            })

    except Exception as exc:
        result.update({
            "status": "DEGRADED",
            "message": "Read-only MT5 account monitoring failed.",
            "monitoring_error": f"{type(exc).__name__}: {exc}",
        })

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
    try:
        from integrations.nexus_intelligence.notification_bridge import run_once

        result = run_once()
        return {
            **result,
            "workflow": "nexus_dashboard_notification_integration",
            "dispatcher_available": True,
            "external_delivery_enabled": False,
            "external_messages_sent": 0,
        }
    except Exception as exc:
        return {
            "status": "DEGRADED",
            "workflow": "nexus_dashboard_notification_integration",
            "dispatcher_available": False,
            "external_delivery_enabled": False,
            "external_messages_sent": 0,
            "error": f"{type(exc).__name__}: notification integration failed",
        }






def self_improvement_workflow():
    """
    Run NEXUS reliability intelligence inside the shared CORE cycle.

    Observes existing health evidence and proposes corrections.
    Never edits production code or authorizes protected actions.
    """
    from integrations.self_improvement.engine import SelfImprovementEngine

    engine = SelfImprovementEngine(
        report_dir=ROOT / "reports" / "self_improvement"
    )

    result = engine.run()

    if not isinstance(result, dict) or result.get("status") != "success":
        raise RuntimeError("Self-improvement health assessment failed.")

    health_path = ROOT / "reports" / "intelligence" / "division_health.json"
    health_document = read_json(health_path, {})

    if not isinstance(health_document, dict):
        health_document = {}

    previous_divisions = health_document.get("divisions", {})
    if not isinstance(previous_divisions, dict):
        previous_divisions = {}

    existing_proposals = read_json(engine.proposals_file, [])
    if not isinstance(existing_proposals, list):
        existing_proposals = []

    findings = []
    proposals_created = 0

    for name, item in previous_divisions.items():
        if not isinstance(item, dict):
            continue

        status = item.get("status", "UNKNOWN")

        if status not in {"FAILED", "DEGRADED"}:
            continue

        finding_key = f"{name}:{status}"
        findings.append(finding_key)

        already_proposed = any(
            isinstance(proposal, dict)
            and isinstance(proposal.get("evidence"), dict)
            and proposal["evidence"].get("finding_key") == finding_key
            and proposal.get("status") in {"awaiting_review", "blocked"}
            for proposal in existing_proposals
        )

        if already_proposed:
            continue

        evidence = {
            "finding_key": finding_key,
            "division": name,
            "observed_status": status,
            "source": "nexus_core_division_health",
            "observed_at": health_document.get("timestamp"),
            "health_evidence": item,
        }

        engine.record_event(
            category="core_division_health",
            severity="error",
            message=f"NEXUS CORE observed degraded division: {name}",
            metadata=evidence,
        )

        proposal = engine.propose(
            title=f"Investigate NEXUS division: {name}",
            description=(
                f"NEXUS CORE previously reported {name} as {status}. "
                "Review the persistent evidence, prepare a corrective "
                "change, and validate it in isolation before release."
            ),
            action="code_change",
            evidence=evidence,
        )

        existing_proposals.append(proposal)
        proposals_created += 1

    return {
        "status": "MONITORING" if findings else "HEALTHY",
        "workflow": "nexus_self_improvement_reliability",
        "health_assessment": result.get("health", {}),
        "previous_cycle_findings": findings,
        "proposals_created": proposals_created,
        "requires_human_approval": True,
        "automatic_production_changes": False,
        "financial_execution": False,
        "wallet_signing": False,
        "live_mt5_execution": False,
    }


# Central registry connecting each division to its existing workflow.
SAFE_WORKFLOWS = {
    "trading": trading_workflow,
    "nft": nft_workflow,
    "football": football_workflow,
    "aviator": aviator_workflow,
    "notifications": notification_workflow,
    "web3": web3_workflow,
    "mt5": mt5_workflow,
    "airdrop": airdrop_workflow,
    "security": security_workflow,
    "mining": mining_workflow,
    "self_improvement": self_improvement_workflow,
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

# NEXUS_CONSOLIDATED_RELIABILITY_LAYER_V1

import json as _nx_json
import os as _nx_os
import time as _nx_time
import uuid as _nx_uuid
from datetime import datetime as _nx_datetime, timezone as _nx_timezone

_NX_DIR = ROOT / "reports" / "intelligence"
_NX_AUDIT = _NX_DIR / "workflow_audit.jsonl"
_NX_EVENTS = _NX_DIR / "notification_events.jsonl"
_NX_HEALTH = _NX_DIR / "division_health.json"

_NX_DENIED = (
    "financial_execution",
    "betting_execution",
    "wallet_signing",
    "live_mt5_execution",
    "nft_purchase_execution",
    "nft_sale_execution",
    "airdrop_claim_execution",
    "miner_start_execution",
)

def _nx_now():
    return _nx_datetime.now(_nx_timezone.utc).isoformat()

def _nx_append(path, data):
    _NX_DIR.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_nx_json.dumps(data, default=str) + "\n")
        handle.flush()
        _nx_os.fsync(handle.fileno())

def _nx_audit(division, event, status, details=None):
    _nx_append(_NX_AUDIT, {
        "id": str(_nx_uuid.uuid4()),
        "timestamp": _nx_now(),
        "division": division,
        "event": event,
        "status": status,
        "details": details or {},
    })

def _nx_event(division, status, details=None):
    _nx_append(_NX_EVENTS, {
        "id": str(_nx_uuid.uuid4()),
        "timestamp": _nx_now(),
        "division": division,
        "event": "WORKFLOW_STATUS",
        "status": status,
        "details": details or {},
        "delivery_status": "QUEUED",
        "external_delivery": False,
    })

def _nx_atomic_json_write(path, data):
    """Persist JSON atomically without failing a completed workflow cycle."""
    temporary = path.with_name(path.name + ".nexus-tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(
            _nx_json.dumps(data, indent=2, default=str),
            encoding="utf-8",
        )
        _nx_os.replace(temporary, path)
        return None
    except Exception as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return {
            "operation": "atomic_json_write",
            "path": path.name,
            "error_type": type(exc).__name__,
            "message": str(exc)[:300],
        }


def _nx_record_safely(writer, *args):
    """Record reliability metadata without replaying a completed workflow."""
    try:
        writer(*args)
        return None
    except Exception as exc:
        return {
            "operation": getattr(writer, "__name__", "reliability_write"),
            "error_type": type(exc).__name__,
            "message": str(exc)[:500],
        }


def _nx_wrap(name, function):
    """Execute a workflow with opt-in retries and independent audit handling."""
    def execute():
        retry_safe = getattr(function, "_nexus_retry_safe", False) is True
        max_attempts = 3 if retry_safe else 1
        last_error = None

        for attempt in range(1, max_attempts + 1):
            try:
                result = function()
                if not isinstance(result, dict):
                    raise RuntimeError(
                        "Workflow returned a non-dictionary result."
                    )
            except Exception as exc:
                last_error = exc

                warning = _nx_record_safely(
                    _nx_audit,
                    name,
                    "WORKFLOW_ATTEMPT_FAILED",
                    "RETRYING" if attempt < max_attempts else "FAILED",
                    {
                        "attempt": attempt,
                        "retry_safe": retry_safe,
                        "error": type(exc).__name__,
                        "message": str(exc)[:500],
                    },
                )

                if attempt < max_attempts:
                    _nx_time.sleep(attempt)
                    continue

                _nx_record_safely(
                    _nx_event,
                    name,
                    "FAILED",
                    {
                        "error": type(last_error).__name__,
                        "message": str(last_error)[:500],
                    },
                )
                raise last_error

            # The workflow has succeeded. Nothing below this point may
            # cause it to execute again.
            status = result.get("status", "UNKNOWN")
            warnings = []

            audit_warning = _nx_record_safely(
                _nx_audit,
                name,
                "WORKFLOW_COMPLETED",
                status,
                {"attempt": attempt},
            )
            if audit_warning:
                warnings.append(audit_warning)

            event_warning = _nx_record_safely(
                _nx_event,
                name,
                status,
                {"workflow": result.get("workflow", name)},
            )
            if event_warning:
                warnings.append(event_warning)

            if warnings:
                result["reliability_warnings"] = warnings
                result["audit_persistence_degraded"] = True

            return result

        raise last_error

    execute.__name__ = function.__name__
    execute.__doc__ = function.__doc__
    return execute

# Preserve all existing workflow implementations.
for _nx_name, _nx_function in list(SAFE_WORKFLOWS.items()):
    SAFE_WORKFLOWS[_nx_name] = _nx_wrap(_nx_name, _nx_function)

_NX_ORIGINAL_CYCLE = run_intelligence_cycle

def run_intelligence_cycle():
    cycle_warnings = []

    start_warning = _nx_record_safely(
        _nx_audit, "nexus_core", "CYCLE_STARTED", "RUNNING"
    )
    if start_warning:
        cycle_warnings.append(start_warning)

    report = _NX_ORIGINAL_CYCLE()

    if not isinstance(report, dict):
        raise RuntimeError("Invalid intelligence cycle report.")

    divisions = report.get("divisions", {})
    health = {}

    for name, result in divisions.items():
        if not isinstance(result, dict):
            continue

        status = result.get("status", "UNKNOWN")

        health[name] = {
            "status": status,
            "healthy": status in ("HEALTHY", "MONITORING"),
            "workflow_executed": result.get("workflow_executed", False),
            "last_run": result.get("last_run"),
        }

    permissions = report.setdefault("permissions", {})

    for flag in _NX_DENIED:
        permissions[flag] = False
        report[flag] = False

    report.update({
        "financial_execution": False,
        "betting_execution": False,
        "wallet_signing": False,
        "live_mt5_execution": False,
        "nft_transactions": False,
        "airdrop_claims_submitted": 0,
        "miner_start_called": False,
    })

    healthy = sum(x["healthy"] for x in health.values())
    degraded = sum(
        x["status"] in ("DEGRADED", "FAILED")
        for x in health.values()
    )
    needs_input = sum(
        x["status"] == "NEEDS_INPUT"
        for x in health.values()
    )

    report["health_summary"] = {
        "total_divisions": len(health),
        "healthy": healthy,
        "degraded": degraded,
        "needs_input": needs_input,
    }

    report["reliability"] = {
        "enabled": True,
        "timestamp": _nx_now(),
        "retry_attempts": 1,
        "max_retry_attempts": 3,
        "retry_policy": "Retries require an explicit retry-safe workflow marker.",
        "audit_logging": True,
        "notification_event_queue": True,
        "external_delivery_enabled": False,
        "health_checks": health,
    }

    persistence_warnings = []

    health_warning = _nx_atomic_json_write(
        _NX_HEALTH,
        {
            "timestamp": _nx_now(),
            "overall_status": report.get("overall_status"),
            "summary": report["health_summary"],
            "divisions": health,
        },
    )
    if health_warning:
        persistence_warnings.append(health_warning)

    report_path = _NX_DIR / "latest_intelligence_status.json"
    report_warning = _nx_atomic_json_write(report_path, report)
    if report_warning:
        persistence_warnings.append(report_warning)

    completion_warning = _nx_record_safely(
        _nx_audit,
        "nexus_core",
        "CYCLE_COMPLETED",
        report.get("overall_status", "UNKNOWN"),
        report["health_summary"],
    )
    if completion_warning:
        cycle_warnings.append(completion_warning)

    if cycle_warnings:
        report["reliability"]["audit_persistence_degraded"] = True
        report["reliability"]["warnings"] = cycle_warnings

    if persistence_warnings:
        report["reliability"]["report_persistence_degraded"] = True
        report["reliability"].setdefault("warnings", []).extend(
            persistence_warnings
        )
        report["reliability"]["persistence_warnings"] = persistence_warnings

        # Best-effort second write; a failure must not fail the cycle.
        _nx_atomic_json_write(report_path, report)

    return report
