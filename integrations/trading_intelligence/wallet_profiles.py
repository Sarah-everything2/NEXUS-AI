"""Read-only, chain-scoped wallet evidence profiles for NEXUS-AI."""

from integrations.web3 import event_store


EVM_CHAINS = {"ethereum", "bnb", "base"}
SUPPORTED_CHAINS = {"ethereum", "bnb", "base", "solana"}


def _validate_limit(value, name="limit", maximum=500):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer.")
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}.")


def get_wallet_profile(
    chain, wallet, *, history_limit=500, _profile=None
):
    """Build a transparent evidence profile for one chain and wallet."""
    if chain not in SUPPORTED_CHAINS:
        raise ValueError("Unsupported chain.")

    _validate_limit(history_limit, "history_limit")
    wallet = event_store._validate_wallet_address(chain, wallet)

    if _profile is not None:
        if _profile.get("chain") != chain or _profile.get("wallet") != wallet:
            raise ValueError("Supplied profile does not match chain and wallet.")
        profile = _profile
    else:
        profiles = event_store.list_wallet_profiles(chain, limit=500)
        profile = next(
            (item for item in profiles if item["wallet"] == wallet),
            None,
        )

    transfers = (
        event_store.list_wallet_transfers(
            chain, wallet, limit=history_limit
        )
        if chain in EVM_CHAINS
        else []
    )
    activities = event_store.list_wallet_activity(
        chain, wallet, limit=history_limit
    )

    incoming = sum(
        1 for item in transfers if item["direction"] == "INCOMING"
    )
    outgoing = sum(
        1 for item in transfers if item["direction"] == "OUTGOING"
    )

    complete = sum(
        1 for item in transfers
        if item["tx_hash"] is not None and item["log_index"] is not None
    )
    incomplete = len(transfers) - complete

    unique_transactions = {
        item["tx_hash"] for item in transfers
        if item["tx_hash"] is not None
    }
    unique_transactions.update(
        item["signature"] for item in activities
    )

    assets = {}

    def asset_entry(asset):
        if asset not in assets:
            assets[asset] = {
                "asset": asset,
                "transfer_in_count": 0,
                "transfer_out_count": 0,
                "raw_incoming_total": 0,
                "raw_outgoing_total": 0,
                "balance_increase_count": 0,
                "balance_decrease_count": 0,
                "raw_balance_increase_total": 0,
                "raw_balance_decrease_total": 0,
                "decimals_observed": set(),
            }
        return assets[asset]

    for item in transfers:
        entry = asset_entry(item["contract"])
        amount = item["amount_raw"]

        if item["direction"] == "INCOMING":
            entry["transfer_in_count"] += 1
            entry["raw_incoming_total"] += amount
        else:
            entry["transfer_out_count"] += 1
            entry["raw_outgoing_total"] += amount

        if item["decimals"] is not None:
            entry["decimals_observed"].add(item["decimals"])

    for item in activities:
        entry = asset_entry(item["mint"])
        delta = item["raw_delta"]

        if item["activity"] == "TOKEN_BALANCE_INCREASE":
            entry["balance_increase_count"] += 1
            entry["raw_balance_increase_total"] += abs(delta)
        else:
            entry["balance_decrease_count"] += 1
            entry["raw_balance_decrease_total"] += abs(delta)

        entry["decimals_observed"].add(item["decimals"])

    asset_results = []
    for entry in assets.values():
        entry["raw_incoming_total"] = str(entry["raw_incoming_total"])
        entry["raw_outgoing_total"] = str(entry["raw_outgoing_total"])
        entry["raw_balance_increase_total"] = str(
            entry["raw_balance_increase_total"]
        )
        entry["raw_balance_decrease_total"] = str(
            entry["raw_balance_decrease_total"]
        )
        entry["decimals_observed"] = sorted(entry["decimals_observed"])
        asset_results.append(entry)

    timestamps = [
        item["observed_at"] for item in transfers + activities
        if item.get("observed_at")
    ]

    return {
        "chain": chain,
        "wallet": wallet,
        "profile": profile,
        "observed_activity_count": len(transfers) + len(activities),
        "transfer_count": len(transfers),
        "incoming_transfer_count": incoming,
        "outgoing_transfer_count": outgoing,
        "balance_observation_count": len(activities),
        "unique_asset_count": len(assets),
        "unique_transaction_count": len(unique_transactions),
        "complete_transfer_metadata_count": complete,
        "incomplete_transfer_metadata_count": incomplete,
        "transfer_metadata_scope": (
            "TX_HASH_AND_LOG_INDEX_PRESENCE_ONLY_NOT_FINALITY_VERIFIED"
            if transfers
            else "NO_TRANSFER_METADATA"
        ),
        "transfer_evidence_status": (
            "NO_TRANSFER_EVIDENCE"
            if not transfers
            else (
                "COMPLETE_EVENT_METADATA"
                if incomplete == 0
                else (
                    "INCOMPLETE_EVENT_METADATA"
                    if complete == 0
                    else "MIXED_EVENT_METADATA"
                )
            )
        ),
        "balance_evidence_status": (
            "BALANCE_CHANGE_OBSERVATION"
            if activities
            else "NO_BALANCE_OBSERVATIONS"
        ),
        "first_observed_at": min(timestamps) if timestamps else None,
        "last_observed_at": max(timestamps) if timestamps else None,
        "assets": sorted(asset_results, key=lambda item: item["asset"]),
        "performance_assessment": {
            "status": "INSUFFICIENT_SWAP_AND_PRICE_EVIDENCE",
            "win_rate": None,
            "profitability": None,
        },
        "whale_assessment": {
            "status": "INSUFFICIENT_USD_VALUATION_EVIDENCE",
            "classification": None,
        },
        "ranking_basis": "OBSERVED_ACTIVITY_ONLY",
        "execution_authorized": False,
    }


def rank_wallet_profiles(
    chain=None, *, limit=100, history_limit=500
):
    """Rank separate chain/wallet profiles by observed activity only."""
    if chain is not None and chain not in SUPPORTED_CHAINS:
        raise ValueError("Unsupported chain.")

    _validate_limit(limit, "limit", maximum=100)
    _validate_limit(history_limit, "history_limit")

    # Read the complete catalogue in bounded pages. The deterministic
    # secondary ordering in the store keeps page boundaries stable.
    profiles = []
    offset = 0
    page_size = 500

    while True:
        page = event_store.list_wallet_profiles(
            chain, limit=page_size, offset=offset
        )
        profiles.extend(page)

        if len(page) < page_size:
            break

        offset += page_size

    results = [
        get_wallet_profile(
            item["chain"],
            item["wallet"],
            history_limit=history_limit,
            _profile=item,
        )
        for item in profiles
    ]

    results.sort(
        key=lambda item: (
            item["observed_activity_count"],
            item["complete_transfer_metadata_count"],
            item["unique_transaction_count"],
        ),
        reverse=True,
    )

    for index, item in enumerate(results[:limit], start=1):
        item["activity_rank"] = index

    return {
        "ranking_basis": "OBSERVED_ACTIVITY_ONLY",
        "catalogue_profiles_scanned": len(profiles),
        "chain_filter": chain,
        "count": min(len(results), limit),
        "profiles": results[:limit],
        "execution_authorized": False,
    }
