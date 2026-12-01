import pytest

from integrations.trading_intelligence.evm_swaps import (
    UNISWAP_V2_SWAP_TOPIC,
    UNISWAP_V3_SWAP_TOPIC,
    decode_uniswap_v2_swap,
    decode_uniswap_v3_swap,
)


POOL = "0x" + "1" * 40
SENDER = "0x" + "2" * 40
RECIPIENT = "0x" + "3" * 40
TX_HASH = "0x" + "a" * 64


def word(value):
    return format(value % (1 << 256), "064x")


def indexed(address):
    return "0x" + ("0" * 24) + address[2:]


def payload(topic, data, sender=SENDER, recipient=RECIPIENT):
    return {
        "address": POOL,
        "transaction_hash": TX_HASH,
        "log_index": 7,
        "topics": [
            topic,
            indexed(sender),
            indexed(recipient),
        ],
        "data": "0x" + "".join(word(value) for value in data),
    }


def test_decodes_v2_swap_without_inventing_wallet_identity():
    event = payload(
        UNISWAP_V2_SWAP_TOPIC,
        [1000, 0, 0, 2000],
    )

    result = decode_uniswap_v2_swap(event)

    assert result["valid"] is True
    assert result["protocol_format"] == "UNISWAP_V2_COMPATIBLE"
    assert result["amount0_in_raw"] == 1000
    assert result["amount1_out_raw"] == 2000
    assert result["pool_flow"] == "TOKEN0_IN_TOKEN1_OUT"
    assert result["trader_wallet"] is None
    assert result["trade_direction_verified"] is False
    assert result["pool_verified"] is False
    assert result["candidate_for_copy_trade"] is False
    assert result["execution"] is False


def test_rejects_malformed_v2_data():
    event = payload(UNISWAP_V2_SWAP_TOPIC, [1000, 0, 0, 2000])
    event["data"] = "0x1234"

    result = decode_uniswap_v2_swap(event)

    assert result == {
        "valid": False,
        "reason": "INVALID_V2_SWAP_DATA",
    }


def test_rejects_wrong_v2_topic():
    event = payload("0x" + "f" * 64, [1000, 0, 0, 2000])

    assert decode_uniswap_v2_swap(event)["reason"] == "NOT_V2_SWAP_EVENT"


def test_decodes_v3_signed_token_deltas():
    event = payload(
        UNISWAP_V3_SWAP_TOPIC,
        [
            1000,
            -2000,
            1 << 96,
            50000,
            12,
        ],
    )

    result = decode_uniswap_v3_swap(event)

    assert result["valid"] is True
    assert result["amount0_delta_raw"] == 1000
    assert result["amount1_delta_raw"] == -2000
    assert result["sqrt_price_x96"] == 1 << 96
    assert result["liquidity"] == 50000
    assert result["tick"] == 12
    assert result["pool_flow"] == "TOKEN0_IN_TOKEN1_OUT"
    assert result["trade_direction"] == "unknown"
    assert result["candidate_for_copy_trade"] is False


def test_decodes_negative_v3_tick():
    event = payload(
        UNISWAP_V3_SWAP_TOPIC,
        [1000, -2000, 1 << 96, 50000, -12],
    )

    result = decode_uniswap_v3_swap(event)

    assert result["valid"] is True
    assert result["tick"] == -12


def test_rejects_v3_deltas_with_same_sign():
    event = payload(
        UNISWAP_V3_SWAP_TOPIC,
        [1000, 2000, 1 << 96, 50000, 0],
    )

    result = decode_uniswap_v3_swap(event)

    assert result["valid"] is False
    assert result["reason"] == "INVALID_V3_SWAP_DELTAS"


def test_rejects_missing_transaction_metadata():
    event = payload(
        UNISWAP_V2_SWAP_TOPIC,
        [1000, 0, 0, 2000],
    )
    del event["transaction_hash"]

    result = decode_uniswap_v2_swap(event)

    assert result["valid"] is False
    assert result["reason"] == "INVALID_SWAP_LOG_METADATA"


@pytest.mark.parametrize("decoder,topic,values", [
    (
        decode_uniswap_v2_swap,
        UNISWAP_V2_SWAP_TOPIC,
        [1000, 0, 0, 2000],
    ),
    (
        decode_uniswap_v3_swap,
        UNISWAP_V3_SWAP_TOPIC,
        [1000, -2000, 1 << 96, 50000, 0],
    ),
])
def test_rejects_invalid_indexed_addresses(decoder, topic, values):
    event = payload(topic, values)
    event["topics"][1] = "0x" + "f" * 64

    result = decoder(event)

    assert result["valid"] is False
    assert result["reason"] in {
        "INVALID_V2_INDEXED_ADDRESS",
        "INVALID_V3_INDEXED_ADDRESS",
    }
