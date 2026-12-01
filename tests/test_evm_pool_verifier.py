import pytest

from integrations.web3 import pool_registry
from integrations.web3.client import Web3ProviderError


POOL = "0x" + "a" * 40
TOKEN0 = "0x" + "1" * 40
TOKEN1 = "0x" + "2" * 40
FACTORY = pool_registry.FACTORIES["ethereum"]["uniswap_v3"]


def word_address(address):
    return "0x" + address[2:].rjust(64, "0")


def word_uint(value):
    return "0x" + format(value, "064x")


def successful_rpc(method, params):
    if method == "eth_chainId":
        return "0x1"

    call = params[0]
    target = call["to"].lower()
    data = call["data"]

    if target == POOL and data == pool_registry.SELECTORS["token0"]:
        return word_address(TOKEN0)
    if target == POOL and data == pool_registry.SELECTORS["token1"]:
        return word_address(TOKEN1)
    if target == POOL and data == pool_registry.SELECTORS["fee"]:
        return word_uint(3000)
    if target == POOL and data == pool_registry.SELECTORS["factory"]:
        return word_address(FACTORY)
    if target == FACTORY and data.startswith(pool_registry.SELECTORS["getPool"]):
        return word_address(POOL)

    raise AssertionError(f"Unexpected RPC call: {method} {params}")


def test_verifies_pool_using_chain_and_factory_lookup():
    result = pool_registry.verify_uniswap_v3_pool(
        "ethereum", POOL, rpc_call=successful_rpc
    )

    assert result["status"] == "VERIFIED_UNISWAP_V3_POOL"
    assert result["pool_verified"] is True
    assert result["factory"] == FACTORY
    assert result["token0"] == TOKEN0
    assert result["token1"] == TOKEN1
    assert result["fee"] == 3000
    assert result["candidate_for_copy_trade"] is False
    assert result["execution"] is False


def test_rejects_wrong_chain_id():
    def rpc(method, params):
        if method == "eth_chainId":
            return "0x38"
        return successful_rpc(method, params)

    result = pool_registry.verify_uniswap_v3_pool(
        "ethereum", POOL, rpc_call=rpc
    )
    assert result["status"] == "CHAIN_ID_MISMATCH"
    assert result["pool_verified"] is False


def test_rejects_unapproved_pool_factory():
    def rpc(method, params):
        if method == "eth_chainId":
            return "0x1"
        if method == "eth_call" and params[0]["data"] == pool_registry.SELECTORS["factory"]:
            return word_address("0x" + "9" * 40)
        return successful_rpc(method, params)

    result = pool_registry.verify_uniswap_v3_pool(
        "ethereum", POOL, rpc_call=rpc
    )
    assert result["status"] == "UNAPPROVED_POOL_FACTORY"
    assert result["pool_verified"] is False


def test_rejects_factory_lookup_mismatch():
    def rpc(method, params):
        if method == "eth_call" and params[0]["to"].lower() == FACTORY:
            return word_address("0x" + "b" * 40)
        return successful_rpc(method, params)

    result = pool_registry.verify_uniswap_v3_pool(
        "ethereum", POOL, rpc_call=rpc
    )
    assert result["status"] == "FACTORY_POOL_MISMATCH"
    assert result["pool_verified"] is False


def test_rejects_invalid_pool_address():
    with pytest.raises(ValueError):
        pool_registry.verify_uniswap_v3_pool(
            "ethereum", "not-an-address", rpc_call=successful_rpc
        )


def test_rejects_unsupported_chain():
    with pytest.raises(ValueError):
        pool_registry.verify_uniswap_v3_pool(
            "solana", POOL, rpc_call=successful_rpc
        )


def test_rpc_errors_are_not_treated_as_verification():
    def rpc(method, params):
        raise Web3ProviderError("RPC unavailable")

    with pytest.raises(Web3ProviderError):
        pool_registry.verify_uniswap_v3_pool(
            "ethereum", POOL, rpc_call=rpc
        )
