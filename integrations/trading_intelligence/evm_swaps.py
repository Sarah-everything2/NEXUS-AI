"""Strict decoding of Uniswap-compatible EVM pool swap logs.

Decoding is not pool verification, wallet attribution, or trade authorization.
"""
import re


ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
WORD_RE = re.compile(r"^0x[a-fA-F0-9]{64}$")
TX_HASH_RE = WORD_RE

# keccak256 event signatures from the official Uniswap interfaces.
UNISWAP_V2_SWAP_TOPIC = (
    "0xd78ad95fa46c994b6551d0da85fc275f"
    "e613ce37657fb8d5e3d130840159d822"
)
UNISWAP_V3_SWAP_TOPIC = (
    "0xc42079f94a6350d7e6235f29174924f"
    "928cc2ac818eb64fed8004e115fbcca67"
)


def _indexed_address(value):
    if not isinstance(value, str) or not WORD_RE.fullmatch(value):
        return None
    if value[2:26] != "0" * 24:
        return None
    return "0x" + value[-40:].lower()


def _metadata(payload):
    if not isinstance(payload, dict):
        return None

    pool = payload.get("address")
    tx_hash = payload.get(
        "transaction_hash", payload.get("transactionHash")
    )
    log_index = payload.get("log_index", payload.get("logIndex"))

    if not isinstance(pool, str) or not ADDRESS_RE.fullmatch(pool):
        return None
    if not isinstance(tx_hash, str) or not TX_HASH_RE.fullmatch(tx_hash):
        return None
    if (
        isinstance(log_index, bool)
        or not isinstance(log_index, int)
        or log_index < 0
    ):
        return None

    return {
        "pool_address": pool.lower(),
        "transaction_hash": tx_hash.lower(),
        "log_index": log_index,
    }


def _data_words(data, expected_count):
    if not isinstance(data, str) or not data.startswith("0x"):
        return None

    body = data[2:]
    if len(body) != expected_count * 64:
        return None
    if not re.fullmatch(r"[0-9a-fA-F]+", body):
        return None

    return [
        int(body[index:index + 64], 16)
        for index in range(0, len(body), 64)
    ]


def _signed(value, bits):
    sign_bit = 1 << (bits - 1)
    return value - (1 << bits) if value & sign_bit else value


def decode_uniswap_v2_swap(payload):
    """Decode a V2 Swap log. Does not verify pool or trader identity."""
    if not isinstance(payload, dict):
        return {"valid": False, "reason": "INVALID_PAYLOAD"}

    topics = payload.get("topics")
    if not isinstance(topics, list) or len(topics) != 3:
        return {"valid": False, "reason": "INVALID_V2_SWAP_TOPICS"}

    if not all(isinstance(item, str) for item in topics):
        return {"valid": False, "reason": "INVALID_V2_SWAP_TOPICS"}

    if topics[0].lower() != UNISWAP_V2_SWAP_TOPIC:
        return {"valid": False, "reason": "NOT_V2_SWAP_EVENT"}

    sender = _indexed_address(topics[1])
    recipient = _indexed_address(topics[2])
    if sender is None or recipient is None:
        return {"valid": False, "reason": "INVALID_V2_INDEXED_ADDRESS"}

    metadata = _metadata(payload)
    if metadata is None:
        return {"valid": False, "reason": "INVALID_SWAP_LOG_METADATA"}

    values = _data_words(payload.get("data"), 4)
    if values is None:
        return {"valid": False, "reason": "INVALID_V2_SWAP_DATA"}

    amount0_in, amount1_in, amount0_out, amount1_out = values
    if not any(values):
        return {"valid": False, "reason": "ZERO_VALUE_SWAP"}

    if amount0_in and amount1_out and not amount1_in and not amount0_out:
        pool_flow = "TOKEN0_IN_TOKEN1_OUT"
    elif amount1_in and amount0_out and not amount0_in and not amount1_out:
        pool_flow = "TOKEN1_IN_TOKEN0_OUT"
    else:
        pool_flow = "COMPLEX_OR_AMBIGUOUS_FLOW"

    return {
        "valid": True,
        **metadata,
        "protocol_format": "UNISWAP_V2_COMPATIBLE",
        "event_type": "pool_swap",
        "sender": sender,
        "recipient": recipient,
        "amount0_in_raw": amount0_in,
        "amount1_in_raw": amount1_in,
        "amount0_out_raw": amount0_out,
        "amount1_out_raw": amount1_out,
        "pool_flow": pool_flow,
        "trader_wallet": None,
        "trade_direction": "unknown",
        "trade_direction_verified": False,
        "pool_verified": False,
        "candidate_for_copy_trade": False,
        "execution": False,
    }


def decode_uniswap_v3_swap(payload):
    """Decode a V3 Swap log. Does not verify pool or trader identity."""
    if not isinstance(payload, dict):
        return {"valid": False, "reason": "INVALID_PAYLOAD"}

    topics = payload.get("topics")
    if not isinstance(topics, list) or len(topics) != 3:
        return {"valid": False, "reason": "INVALID_V3_SWAP_TOPICS"}

    if not all(isinstance(item, str) for item in topics):
        return {"valid": False, "reason": "INVALID_V3_SWAP_TOPICS"}

    if topics[0].lower() != UNISWAP_V3_SWAP_TOPIC:
        return {"valid": False, "reason": "NOT_V3_SWAP_EVENT"}

    sender = _indexed_address(topics[1])
    recipient = _indexed_address(topics[2])
    if sender is None or recipient is None:
        return {"valid": False, "reason": "INVALID_V3_INDEXED_ADDRESS"}

    metadata = _metadata(payload)
    if metadata is None:
        return {"valid": False, "reason": "INVALID_SWAP_LOG_METADATA"}

    values = _data_words(payload.get("data"), 5)
    if values is None:
        return {"valid": False, "reason": "INVALID_V3_SWAP_DATA"}

    amount0 = _signed(values[0], 256)
    amount1 = _signed(values[1], 256)
    sqrt_price_x96, liquidity, raw_tick = values[2:]

    if amount0 == 0 or amount1 == 0 or (amount0 > 0) == (amount1 > 0):
        return {"valid": False, "reason": "INVALID_V3_SWAP_DELTAS"}

    if sqrt_price_x96 <= 0 or sqrt_price_x96 >= (1 << 160):
        return {"valid": False, "reason": "INVALID_V3_SQRT_PRICE"}

    if liquidity >= (1 << 128):
        return {"valid": False, "reason": "INVALID_V3_LIQUIDITY"}

    tick = _signed(raw_tick, 256)
    if tick < -(1 << 23) or tick >= (1 << 23):
        return {"valid": False, "reason": "INVALID_V3_TICK"}

    pool_flow = (
        "TOKEN0_IN_TOKEN1_OUT" if amount0 > 0
        else "TOKEN1_IN_TOKEN0_OUT"
    )

    return {
        "valid": True,
        **metadata,
        "protocol_format": "UNISWAP_V3_COMPATIBLE",
        "event_type": "pool_swap",
        "sender": sender,
        "recipient": recipient,
        "amount0_delta_raw": amount0,
        "amount1_delta_raw": amount1,
        "sqrt_price_x96": sqrt_price_x96,
        "liquidity": liquidity,
        "tick": tick,
        "pool_flow": pool_flow,
        "trader_wallet": None,
        "trade_direction": "unknown",
        "trade_direction_verified": False,
        "pool_verified": False,
        "candidate_for_copy_trade": False,
        "execution": False,
    }
