"""NEXUS-AI consolidated read-only public-data integration."""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request

from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("nexus.public_data")

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports" / "intelligence"

EXECUTION_SAFETY = {
    "financial_execution": False,
    "betting_execution": False,
    "wallet_signing": False,
    "live_mt5_execution": False,
    "nft_purchase_execution": False,
    "nft_sale_execution": False,
    "airdrop_claim_execution": False,
    "miner_start_execution": False,
}

LEAGUES = {
    "england": "eng.1",
    "spain": "esp.1",
    "germany": "ger.1",
    "italy": "ita.1",
    "france": "fra.1",
    "usa": "usa.1",
}


def _save(name, payload):
    REPORTS.mkdir(parents=True, exist_ok=True)
    target = REPORTS / name
    temporary = target.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, default=str),
        encoding="utf-8",
    )
    temporary.replace(target)


def _get_json(url, timeout=30, retries=3):
    import ssl
    import time
    import urllib.error

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "NEXUS-AI/1.0",
            "Accept": "application/json",
        },
    )

    last_error = None

    for attempt in range(retries):
        try:
            with urllib.request.urlopen(
                request,
                timeout=timeout,
            ) as response:
                if response.status != 200:
                    raise RuntimeError(
                        f"Provider HTTP status: {response.status}"
                    )

                return json.loads(
                    response.read().decode("utf-8")
                )

        except urllib.error.HTTPError as exc:
            last_error = exc

            if exc.code not in (429, 500, 502, 503, 504):
                raise

        except (
            urllib.error.URLError,
            TimeoutError,
            ssl.SSLError,
        ) as exc:
            last_error = exc

        if attempt < retries - 1:
            time.sleep(2 ** attempt)

    raise RuntimeError(
        f"Football provider unavailable after {retries} attempts: "
        f"{last_error}"
    ) from last_error

def fetch_football_fixtures(league="england", date=None):
    code = LEAGUES.get(str(league).lower())
    if not code:
        raise ValueError("Unsupported football league.")

    url = (
        "https://site.api.espn.com/apis/site/v2/sports/soccer/"
        + code
        + "/scoreboard"
    )

    if date:
        parsed = datetime.strptime(date, "%Y%m%d")
        url += "?" + urllib.parse.urlencode({
            "dates": parsed.strftime("%Y%m%d")
        })

    payload = _get_json(url, timeout=10, retries=1)
    records = []

    for event in payload.get("events", []):
        competitions = event.get("competitions") or []
        if not competitions:
            continue

        competition = competitions[0]
        competitors = competition.get("competitors") or []

        home = next(
            (x for x in competitors if x.get("homeAway") == "home"),
            None,
        )
        away = next(
            (x for x in competitors if x.get("homeAway") == "away"),
            None,
        )

        if not home or not away:
            continue

        home_name = (home.get("team") or {}).get("displayName")
        away_name = (away.get("team") or {}).get("displayName")

        def parse_score(item):
            value = item.get("score")
            if value in (None, ""):
                return None
            try:
                result = int(value)
                return result if result >= 0 else None
            except (TypeError, ValueError):
                return None

        status = (
            competition.get("status", {})
            .get("type", {})
            .get("name", "UNKNOWN")
        )

        records.append({
            "match_id": str(event.get("id", "")),
            "date": event.get("date"),
            "home_team": home_name,
            "away_team": away_name,
            "home_score": parse_score(home),
            "away_score": parse_score(away),
            "status": status,
            "source": "ESPN_PUBLIC_SCOREBOARD",
        })

    return records


def validate_football_records(records):
    valid = []
    rejected = []

    for record in records:
        if not record.get("home_team") or not record.get("away_team"):
            rejected.append({
                "record": record,
                "reason": "Missing team name",
            })
            continue

        if record["home_team"] == record["away_team"]:
            rejected.append({
                "record": record,
                "reason": "Identical home and away teams",
            })
            continue

        valid.append(record)

    return {
        "valid": valid,
        "rejected": rejected,
    }


def run_football_cycle(league="england", date=None):
    result = {
        "division": "football",
        "status": "FAILED",
        "source": "ESPN_PUBLIC_SCOREBOARD",
        "execution": False,
    }

    try:
        from integrations.football_intelligence.team_model import (
            validate_matches,
        )

        records = fetch_football_fixtures(league, date)
        checked = validate_football_records(records)

        def is_completed(item):
            status = str(item.get("status", "")).upper()
            return (
                any(marker in status for marker in (
                    "FINAL",
                    "COMPLETED",
                    "FULL_TIME",
                ))
                and item.get("home_score") is not None
                and item.get("away_score") is not None
            )

        completed = [
            item for item in checked["valid"]
            if is_completed(item)
        ]

        # Translate ESPN field names into the existing NEXUS schema.
        historical_candidates = [
            {
                "home_team": item["home_team"],
                "away_team": item["away_team"],
                "home_goals": item["home_score"],
                "away_goals": item["away_score"],
            }
            for item in completed
        ]

        historical = []
        schema_errors = []

        if historical_candidates:
            try:
                historical = validate_matches(
                    historical_candidates,
                    minimum=1,
                )
            except (ValueError, TypeError, KeyError) as exc:
                schema_errors.append(str(exc))

        result.update({
            "status": "MONITORING" if records else "NEEDS_INPUT",
            "fixtures_received": len(records),
            "completed_fixtures": len(completed),
            "historical_matches_validated": len(historical),
            "upcoming_fixtures": [
                item for item in checked["valid"]
                if not is_completed(item)
            ],
            "rejected_records": checked["rejected"],
            "historical_schema_errors": schema_errors,
            "historical_matches": historical,
            "note": (
                "ESPN records are normalized and validated using the "
                "existing NEXUS football validator. Prediction and "
                "backtesting require sufficient validated historical data."
            ),
        })

        if schema_errors:
            result["status"] = "DEGRADED"

    except Exception as exc:
        result.update({
            "status": "DEGRADED",
            "error": "Football provider unavailable or returned invalid data.",
            "error_type": type(exc).__name__,
            "provider_timeout_seconds": 10,
            "fixtures_received": 0,
            "completed_fixtures": 0,
            "historical_matches_validated": 0,
            "upcoming_fixtures": [],
        })

    _save("football_public_data.json", result)
    return result
def run_nft_cycle():
    from integrations.nft_intelligence.opensea import (
        OpenSeaAdapter,
        analyze_collection_stats,
    )

    config_path = ROOT / "config" / "nft_intelligence.json"

    result = {
        "division": "nft",
        "execution": False,
        "purchase_execution": False,
        "sale_execution": False,
        "wallet_signing": False,
    }

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))

        if not config.get("enabled"):
            result.update({
                "status": "DISABLED",
            })
            return result

        if config.get("monitoring_mode") != "read_only":
            raise RuntimeError("NFT monitoring must be read_only.")

        for flag in (
            "purchase_execution",
            "sale_execution",
            "wallet_signing",
        ):
            if config.get(flag) is True:
                raise RuntimeError(f"Unsafe NFT setting: {flag}")

        collections = config.get("collections", [])

        if not collections:
            result.update({
                "status": "NEEDS_INPUT",
                "message": "No NFT collection slugs configured.",
                "collections_monitored": 0,
            })
            _save("nft_public_data.json", result)
            return result

        adapter = OpenSeaAdapter()
        monitored = []
        failures = []

        for item in collections:
            slug = item if isinstance(item, str) else item.get("slug")

            if not isinstance(slug, str) or not slug.strip():
                failures.append({"error": "Invalid collection slug"})
                continue

            try:
                stats = adapter.collection_stats(slug)
                monitored.append({
                    "slug": slug,
                    "stats": stats,
                    "analysis": analyze_collection_stats(stats),
                })
            except Exception as exc:
                failures.append({
                    "slug": slug,
                    "error": str(exc),
                })

        result.update({
            "status": "MONITORING" if monitored else "DEGRADED",
            "collections_monitored": len(monitored),
            "collections": monitored,
            "provider_failures": failures,
        })

    except Exception as exc:
        result.update({
            "status": "DEGRADED",
            "error": str(exc),
        })

    _save("nft_public_data.json", result)
    return result


# ============================================================
# AVIATOR HISTORY ANALYSIS
# ============================================================

def run_aviator_cycle(history_file, platform="sportybet"):
    from integrations.aviator_intelligence.data_sources import load_history
    from integrations.aviator_intelligence.history_analysis import (
        analyze_platform_history,
    )

    result = {
        "division": "aviator",
        "execution": False,
    }

    try:
        path = Path(history_file).expanduser()

        if not path.is_absolute():
            path = ROOT / path

        records = load_history(
            path,
            platform=platform,
            provider="local_history_import",
            game_id="aviator",
        )

        analysis = analyze_platform_history(records)

        result.update({
            "status": "MONITORING",
            "platform": platform,
            "records_loaded": len(records),
            "analysis": analysis,
            "note": "Historical analysis only. No betting execution.",
        })

    except Exception as exc:
        result.update({
            "status": "DEGRADED",
            "error": str(exc),
        })

    _save("aviator_public_data.json", result)
    return result


# ============================================================
# NOTIFICATION EVENT INTEGRATION
# ============================================================

def publish_division_event(
    user_id,
    division,
    title,
    message,
    *,
    channels=("dashboard", "desktop"),
):
    from integrations.notifications.events import publish_notification

    return publish_notification(
        user_id=user_id,
        category=str(division),
        title=str(title),
        message=str(message),
        channels=channels,
    )


# ============================================================
# CONSOLIDATED PUBLIC DATA CYCLE
# ============================================================

def run_public_data_cycle(
    *,
    football_league="england",
    football_date=None,
    aviator_history_file=None,
    token=None,
):
    report = {
        "cycle": "NEXUS_PUBLIC_DATA_INTELLIGENCE",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "safety": EXECUTION_SAFETY.copy(),
        "divisions": {},
    }

    try:
        report["divisions"]["football"] = run_football_cycle(
            football_league,
            football_date,
        )
    except Exception as exc:
        report["divisions"]["football"] = {
            "status": "FAILED",
            "error": str(exc),
        }

    if aviator_history_file:
        try:
            report["divisions"]["aviator"] = run_aviator_cycle(
                aviator_history_file,
            )
        except Exception as exc:
            report["divisions"]["aviator"] = {
                "status": "FAILED",
                "error": str(exc),
            }
    else:
        report["divisions"]["aviator"] = {
            "status": "NEEDS_INPUT",
            "message": "A validated Aviator CSV or JSON history file is required.",
        }

    if token:
        try:
            report["divisions"]["trading"] = analyze_token_market(
                token["chain"],
                token["address"],
            )
        except Exception as exc:
            report["divisions"]["trading"] = {
                "status": "FAILED",
                "error": str(exc),
            }
    else:
        report["divisions"]["trading"] = {
            "status": "NEEDS_INPUT",
            "message": "A token address and supported chain are required.",
        }

    try:
        report["divisions"]["nft"] = run_nft_cycle()
    except Exception as exc:
        report["divisions"]["nft"] = {
            "status": "FAILED",
            "error": str(exc),
        }

    _save("public_data_cycle.json", report)
    return report
