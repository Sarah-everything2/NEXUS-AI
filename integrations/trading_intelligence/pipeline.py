"""Unified read-only analysis of persisted NEXUS Web3 events."""
import re

from integrations.web3 import event_store
from integrations.trading_intelligence.wallet_intelligence import (
    analyze_wallet_event,
)
from integrations.trading_intelligence.strategy import score_market_signal


# keccak256("Transfer(address,address,uint256)")
ERC20_TRANSFER_TOPIC = (
    "0xddf252ad1be2c89b69c2b068fc378daa"
    "952ba7f163c4a11628f55a4df523b3ef"
)
ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
WORD_RE = re.compile(r"^0x[a-fA-F0-9]{64}$")


def _decode_erc20_transfer(payload):
    """Decode only the standard ERC-20 Transfer event."""
    if not isinstance(payload, dict):
        return None

    topics = payload.get("topics")
    data = payload.get("data")

    if not isinstance(topics, list) or not topics:
        return None

    if not isinstance(topics[0], str):
        return None

    if topics[0].lower() != ERC20_TRANSFER_TOPIC:
        return None

    if len(topics) != 3:
        return {"valid": False, "reason": "INVALID_TRANSFER_TOPICS"}

    if not all(isinstance(value, str) and WORD_RE.fullmatch(value)
               for value in topics[1:]):
        return {"valid": False, "reason": "INVALID_TRANSFER_ADDRESS_WORD"}

    if not isinstance(data, str) or not WORD_RE.fullmatch(data):
        return {"valid": False, "reason": "INVALID_TRANSFER_AMOUNT"}

    sender = "0x" + topics[1][-40:].lower()
    recipient = "0x" + topics[2][-40:].lower()

    contract = payload.get("address")
    if not isinstance(contract, str) or not ADDRESS_RE.fullmatch(contract):
        return {"valid": False, "reason": "INVALID_TRANSFER_CONTRACT"}

    tx_hash = payload.get("transaction_hash", payload.get("transactionHash"))
    if tx_hash is not None and (
        not isinstance(tx_hash, str) or not WORD_RE.fullmatch(tx_hash)
    ):
        return {"valid": False, "reason": "INVALID_TRANSACTION_HASH"}

    log_index = payload.get("log_index", payload.get("logIndex"))
    if log_index is not None and (
        isinstance(log_index, bool)
        or not isinstance(log_index, int)
        or log_index < 0
    ):
        return {"valid": False, "reason": "INVALID_LOG_INDEX"}

    return {
        "valid": True,
        "contract": contract.lower(),
        "transaction_hash": tx_hash.lower() if tx_hash else None,
        "log_index": log_index,
        "sender": sender,
        "recipient": recipient,
        "amount_raw": int(data, 16),
        "amount_decimals": None,
        "amount_usd": None,
        "event_type": "erc20_transfer",
        "side": "transfer",
        "trade_direction_verified": False,
    }



def analyze_chain_events(
    chain,
    stream,
    watchlist,
    *,
    limit=100,
    market_observations=None,
    verify_swap_pools=False,
):
    """
    Analyze persisted chain events without signing or submitting transactions.

    Swap decoding is separate from pool verification and wallet attribution.
    Pool verification is optional and read-only. It never authorizes execution.
    """
    if not isinstance(chain, str) or chain not in event_store.CHAINS:
        raise ValueError("Unsupported chain.")

    if not isinstance(watchlist, list) or len(watchlist) > 500:
        raise ValueError("Watchlist must contain at most 500 addresses.")

    if any(
        not isinstance(item, str) or not item.strip() or len(item) > 100
        for item in watchlist
    ):
        raise ValueError("Watchlist contains an invalid address.")

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500.")

    if not isinstance(verify_swap_pools, bool):
        raise ValueError("verify_swap_pools must be a boolean.")

    if market_observations is None:
        market_observations = {}

    if not isinstance(market_observations, dict) or len(market_observations) > 500:
        raise ValueError("market_observations must be an object with at most 500 entries.")

    from integrations.trading_intelligence import evm_swaps
    from integrations.web3 import pool_registry

    events = event_store.list_events(chain, stream, limit=limit)

    results = []
    decoded_transfers = 0
    decoded_swaps = 0
    verified_swaps = 0
    pool_verification_errors = 0
    pool_verification_limit_hits = 0
    opaque_events = 0
    wallet_matches = 0
    market_scores = 0

    # Reuse a pool result within this invocation; never make an RPC call
    # repeatedly for every swap emitted by the same pool.
    verification_cache = {}
    max_distinct_pool_verifications = 20

    for stored in events:
        payload = stored.get("payload", {})
        result = {
            "chain": chain,
            "stream": stream,
            "event_id": stored["event_id"],
            "block_height": stored["block_height"],
            "observed_at": stored.get("observed_at"),
            "event_type": "opaque",
            "wallet_analyses": [],
            "market_analysis": None,
            "trade_direction": "unknown",
            "trade_direction_verified": False,
            "trade_instruction": False,
            "candidate_for_copy_trade": False,
            "execution": False,
        }

        # Solana events must be decoded by the Solana transaction parser.
        if chain == "solana":
            opaque_events += 1
            result["status"] = "SOLANA_TRANSACTION_DETAILS_REQUIRED"
            result["notice"] = (
                "Stored event requires Solana transaction and instruction analysis."
            )
            results.append(result)
            continue

        topics = payload.get("topics") if isinstance(payload, dict) else None
        topic0 = (
            topics[0].lower()
            if isinstance(topics, list)
            and topics
            and isinstance(topics[0], str)
            else None
        )

        # Handle pool swap logs before the ERC-20 Transfer decoder.
        if topic0 in (
            evm_swaps.UNISWAP_V2_SWAP_TOPIC,
            evm_swaps.UNISWAP_V3_SWAP_TOPIC,
        ):
            decoder = (
                evm_swaps.decode_uniswap_v2_swap
                if topic0 == evm_swaps.UNISWAP_V2_SWAP_TOPIC
                else evm_swaps.decode_uniswap_v3_swap
            )
            decoded_swap = decoder(payload)

            if not decoded_swap.get("valid"):
                opaque_events += 1
                result["status"] = decoded_swap.get(
                    "reason", "INVALID_SWAP_EVENT"
                )
                result["notice"] = "Swap log could not be safely decoded."
                results.append(result)
                continue

            decoded_swaps += 1
            pool_verification = None
            pool_verified = False
            status = "DECODED_SWAP_POOL_UNVERIFIED"

            if (
                verify_swap_pools
                and decoded_swap["protocol_format"] == "UNISWAP_V3_COMPATIBLE"
            ):
                pool = decoded_swap["pool_address"]

                if pool in verification_cache:
                    pool_verification = verification_cache[pool]
                elif len(verification_cache) >= max_distinct_pool_verifications:
                    pool_verification_limit_hits += 1
                    status = "POOL_VERIFICATION_BATCH_LIMIT"
                else:
                    try:
                        pool_verification = pool_registry.verify_uniswap_v3_pool(
                            chain, pool
                        )
                    except Exception:
                        # A provider failure must never become a positive result.
                        pool_verification = {
                            "status": "POOL_VERIFICATION_ERROR",
                            "pool_verified": False,
                        }
                        pool_verification_errors += 1

                    verification_cache[pool] = pool_verification

                if pool_verification is not None:
                    pool_verified = (
                        pool_verification.get("status")
                        == "VERIFIED_UNISWAP_V3_POOL"
                        and pool_verification.get("pool_verified") is True
                    )
                    status = pool_verification.get(
                        "status", "POOL_VERIFICATION_ERROR"
                    )

            elif (
                verify_swap_pools
                and decoded_swap["protocol_format"] == "UNISWAP_V2_COMPATIBLE"
            ):
                status = "POOL_VERIFIER_UNAVAILABLE_FOR_VERSION"

            if pool_verified:
                verified_swaps += 1

            result.update({
                "status": status,
                "event_type": "pool_swap",
                "protocol_format": decoded_swap["protocol_format"],
                "pool_address": decoded_swap["pool_address"],
                "transaction_hash": decoded_swap["transaction_hash"],
                "log_index": decoded_swap["log_index"],
                "pool_flow": decoded_swap["pool_flow"],
                "sender": decoded_swap["sender"],
                "recipient": decoded_swap["recipient"],
                "amount0_in_raw": decoded_swap.get("amount0_in_raw"),
                "amount1_in_raw": decoded_swap.get("amount1_in_raw"),
                "amount0_out_raw": decoded_swap.get("amount0_out_raw"),
                "amount1_out_raw": decoded_swap.get("amount1_out_raw"),
                "amount0_delta_raw": decoded_swap.get("amount0_delta_raw"),
                "amount1_delta_raw": decoded_swap.get("amount1_delta_raw"),
                "pool_verified": pool_verified,
                "pool_verification": pool_verification,
                "trader_wallet": None,
                "trade_direction": "unknown",
                "trade_direction_verified": False,
                "candidate_for_copy_trade": False,
                "trade_instruction": False,
                "execution": False,
                "notice": (
                    "Pool-level token flow was decoded. Pool provenance "
                    + ("was verified. " if pool_verified else "is not verified. ")
                    + "The pool event sender and recipient are not assumed "
                    "to be the trader. Transaction-level wallet attribution, "
                    "trade direction and USD valuation are still required."
                ),
            })
            results.append(result)
            continue

        decoded = _decode_erc20_transfer(payload)

        if decoded is None:
            opaque_events += 1
            result["status"] = "UNSUPPORTED_EVENT_FORMAT"
            result["notice"] = (
                "Stored event does not contain enough verified information "
                "to identify a wallet trade."
            )
            results.append(result)
            continue

        if not decoded.get("valid"):
            opaque_events += 1
            result["status"] = decoded["reason"]
            result["notice"] = "Transfer log could not be safely decoded."
            results.append(result)
            continue

        decoded_transfers += 1
        result.update({
            "status": "DECODED_TRANSFER",
            "event_type": decoded["event_type"],
            "contract": decoded["contract"],
            "sender": decoded["sender"],
            "recipient": decoded["recipient"],
            "amount_raw": decoded["amount_raw"],
            "amount_decimals": None,
            "amount_usd": None,
            "side": "transfer",
            "trade_direction_verified": False,
            "notice": (
                "A token transfer is not proof of a buy or sell. "
                "Token decimals, transaction context and trade direction "
                "have not been established."
            ),
        })

        for wallet, direction in (
            (decoded["sender"], "OUTGOING"),
            (decoded["recipient"], "INCOMING"),
        ):
            analysis = analyze_wallet_event(
                {
                    "wallet": wallet,
                    "side": "transfer",
                    "amount_usd": None,
                },
                watchlist,
                chain=chain,
            )
            if analysis["watchlist_match"]:
                persistence = event_store.record_wallet_transfer(
                    chain,
                    {
                        "stream": stream,
                        "event_id": stored["event_id"],
                        "tx_hash": decoded["transaction_hash"],
                        "log_index": decoded["log_index"],
                        "wallet": wallet,
                        "contract": decoded["contract"],
                        "direction": direction,
                        "amount_raw": decoded["amount_raw"],
                        "decimals": None,
                        "block_height": stored["block_height"],
                    },
                )
                wallet_matches += 1
                analysis["transfer_direction"] = direction
                analysis["persistence_status"] = persistence["status"]
                result["wallet_analyses"].append(analysis)

        contract = decoded.get("contract")
        observation = (
            market_observations.get(contract.lower())
            if isinstance(contract, str)
            else None
        )

        if observation is not None:
            result["market_analysis"] = score_market_signal(observation)
            market_scores += 1

        results.append(result)

    return {
        "status": "ANALYZED",
        "chain": chain,
        "stream": stream,
        "events_analyzed": len(results),
        "decoded_transfers": decoded_transfers,
        "decoded_swaps": decoded_swaps,
        "verified_swaps": verified_swaps,
        "pool_verification_errors": pool_verification_errors,
        "pool_verification_limit_hits": pool_verification_limit_hits,
        "opaque_events": opaque_events,
        "watched_wallet_matches": wallet_matches,
        "market_scores": market_scores,
        "events": results,
        "read_only": True,
        "trade_instruction": False,
        "execution": False,
        "transactions_submitted": False,
        "source_warning": (
            "Swap decoding and pool verification do not establish trader identity, "
            "wallet buy/sell direction, profitability or transaction finality. "
            "No copy-trade instruction or execution is produced."
        ),
    }

def analyze_solana_wallet_events(watchlist, *, stream="wallets", limit=50):
    """
    Analyze finalized Solana transactions for watched wallet activity.

    Balance changes are observations, not proof of buys or sells.
    This function is read-only and never submits transactions.
    """
    from integrations.web3 import solana_scanner

    if not isinstance(watchlist, list) or len(watchlist) > 500:
        raise ValueError("watchlist must contain at most 500 addresses.")

    if any(
        not isinstance(item, str)
        or not item.strip()
        or len(item) > 100
        for item in watchlist
    ):
        raise ValueError("watchlist contains an invalid address.")

    if (
        not isinstance(stream, str)
        or not re.fullmatch(r"^[a-z][a-z0-9_-]{0,63}$", stream)
    ):
        raise ValueError("Invalid Solana event stream.")

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")

    watched = {item.strip() for item in watchlist}
    stored_events = event_store.list_events("solana", stream, limit=limit)

    analyzed = []
    matched_wallets = 0
    unavailable = 0
    provider_errors = 0

    for stored in stored_events:
        payload = stored.get("payload", {})
        signature = payload.get("signature") if isinstance(payload, dict) else None

        item = {
            "event_id": stored.get("event_id"),
            "signature": signature,
            "status": "NOT_ANALYZED",
            "wallet_activity": [],
            "trade_direction": "unknown",
            "trade_direction_verified": False,
            "trade_instruction": False,
            "execution": False,
        }

        if not isinstance(signature, str):
            item["status"] = "MISSING_SIGNATURE"
            analyzed.append(item)
            continue

        try:
            transaction = solana_scanner.get_solana_transaction(signature)
        except Exception:
            # Do not expose provider internals or stop the remaining batch.
            provider_errors += 1
            item["status"] = "PROVIDER_ERROR"
            analyzed.append(item)
            continue

        if transaction.get("status") == "TRANSACTION_UNAVAILABLE":
            unavailable += 1
            item["status"] = "TRANSACTION_UNAVAILABLE"
            analyzed.append(item)
            continue

        item.update({
            "status": transaction["status"],
            "slot": transaction["slot"],
            "block_time": transaction["block_time"],
            "fee_lamports": transaction["fee_lamports"],
            "possible_swap_pattern": transaction["possible_swap_pattern"],
        })

        # Failed transactions must never become successful wallet activity.
        if transaction["status"] != "SUCCESS":
            analyzed.append(item)
            continue

        for change in transaction["token_balance_changes"]:
            owner = change.get("owner")

            # Unknown owners cannot safely be attributed to a watched wallet.
            if not isinstance(owner, str) or owner not in watched:
                continue

            delta = change["raw_delta"]

            if delta > 0:
                activity = "TOKEN_BALANCE_INCREASE"
            elif delta < 0:
                activity = "TOKEN_BALANCE_DECREASE"
            else:
                continue

            persistence = event_store.record_wallet_activity(
                "solana",
                {
                    "wallet": owner,
                    "signature": signature,
                    "mint": change["mint"],
                    "block_height": transaction["slot"],
                    "raw_delta": delta,
                    "decimals": change["decimals"],
                },
            )

            item["wallet_activity"].append({
                "wallet": owner,
                "mint": change["mint"],
                "raw_delta": delta,
                "decimals": change["decimals"],
                "activity": activity,
                "persistence_status": persistence["status"],
                "side": "unknown",
                "amount_usd": None,
                "trade_direction_verified": False,
                "candidate_for_copy_trade": False,
            })
            matched_wallets += 1

        analyzed.append(item)

    return {
        "status": "ANALYZED",
        "chain": "solana",
        "stream": stream,
        "events_analyzed": len(analyzed),
        "wallet_activity_matches": matched_wallets,
        "transactions_unavailable": unavailable,
        "provider_errors": provider_errors,
        "events": analyzed,
        "read_only": True,
        "trade_instruction": False,
        "execution": False,
        "transactions_submitted": False,
        "warning": (
            "Token balance changes do not establish buys, sells, "
            "or profitable trades. Swap and instruction analysis "
            "is required before copy-trading signals can be trusted."
        ),
    }
