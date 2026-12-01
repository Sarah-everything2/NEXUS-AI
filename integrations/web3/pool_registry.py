"""Read-only verification of approved Uniswap V3 pools."""
import re

from integrations.web3.client import CHAINS, _bounded_request, Web3ProviderError


ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
ZERO_ADDRESS = "0x" + "0" * 40

CHAIN_IDS = {
    "ethereum": 1,
    "bnb": 56,
    "base": 8453,
}

# Official Uniswap V3 factory deployments.
FACTORIES = {
    "ethereum": {
        "uniswap_v3": "0x1f98431c8ad98523631ae4a59f267346ea31f984",
    },
    "bnb": {
        "uniswap_v3": "0xdb1d10011ad0ff90774d0c6bb92e5c5c8b4461f7",
    },
    "base": {
        "uniswap_v3": "0x33128a8fc17869897dce68ed026d694621f6fdfd",
    },
}

# Read-only selectors from the Uniswap V3 pool/factory interfaces.
SELECTORS = {
    "token0": "0x0dfe1681",
    "token1": "0xd21220a7",
    "fee": "0xddca3f43",
    "factory": "0xc45a0155",
    "getPool": "0x1698ee82",
}


def _valid_address(value):
    return isinstance(value, str) and bool(ADDRESS_RE.fullmatch(value))


def _word_address(value):
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        raise Web3ProviderError("Pool verification returned an invalid ABI address.")
    address = "0x" + value[-40:]
    if address.lower() == ZERO_ADDRESS:
        raise Web3ProviderError("Pool verification returned the zero address.")
    return address.lower()


def _word_uint(value, bits=256):
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        raise Web3ProviderError("Pool verification returned an invalid ABI integer.")
    number = int(value, 16)
    if number >= 2 ** bits:
        raise Web3ProviderError("Pool verification returned an out-of-range integer.")
    return number


def _default_rpc_call(chain, method, params):
    if chain not in CHAINS:
        raise ValueError("Unsupported EVM chain.")
    response = _bounded_request(
        "POST",
        CHAINS[chain]["rpc"],
        json_body={
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params,
        },
    )
    if (
        not isinstance(response, dict)
        or response.get("id") != 1
        or response.get("error")
        or "result" not in response
    ):
        raise Web3ProviderError("EVM RPC returned an invalid verification response.")
    return response["result"]


def _call_address(rpc_call, target, selector):
    result = rpc_call(
        "eth_call",
        [{"to": target, "data": selector}, "latest"],
    )
    return _word_address(result)


def _call_uint(rpc_call, target, selector, bits=256):
    result = rpc_call(
        "eth_call",
        [{"to": target, "data": selector}, "latest"],
    )
    return _word_uint(result, bits)


def _encode_address(address):
    return address.lower()[2:].rjust(64, "0")


def _encode_uint(value):
    return format(value, "064x")


def verify_uniswap_v3_pool(chain, pool_address, *, rpc_call=None):
    """Verify pool provenance by checking pool.factory and factory.getPool.

    rpc_call is injectable for tests and must accept (method, params).
    It must return the JSON-RPC result value, not the outer response object.
    """
    if chain not in CHAIN_IDS:
        raise ValueError("Uniswap V3 verification supports ethereum, bnb and base.")
    if not _valid_address(pool_address):
        raise ValueError("Invalid pool address.")

    pool = pool_address.lower()
    approved_factory = FACTORIES[chain]["uniswap_v3"]
    call = rpc_call or (lambda method, params: _default_rpc_call(chain, method, params))

    try:
        chain_id_hex = call("eth_chainId", [])
        if not isinstance(chain_id_hex, str) or not re.fullmatch(
            r"0x[0-9a-fA-F]+", chain_id_hex
        ):
            raise Web3ProviderError("RPC returned an invalid chain ID.")

        actual_chain_id = int(chain_id_hex, 16)
        if actual_chain_id != CHAIN_IDS[chain]:
            return {
                "status": "CHAIN_ID_MISMATCH",
                "chain": chain,
                "expected_chain_id": CHAIN_IDS[chain],
                "actual_chain_id": actual_chain_id,
                "pool": pool,
                "pool_verified": False,
                "candidate_for_copy_trade": False,
                "execution": False,
                "read_only": True,
            }

        token0 = _call_address(call, pool, SELECTORS["token0"])
        token1 = _call_address(call, pool, SELECTORS["token1"])
        fee = _call_uint(call, pool, SELECTORS["fee"], bits=24)
        pool_factory = _call_address(call, pool, SELECTORS["factory"])

        if token0 == token1:
            raise Web3ProviderError("Pool reports identical token addresses.")

        if pool_factory != approved_factory:
            return {
                "status": "UNAPPROVED_POOL_FACTORY",
                "chain": chain,
                "pool": pool,
                "reported_factory": pool_factory,
                "approved_factory": approved_factory,
                "pool_verified": False,
                "candidate_for_copy_trade": False,
                "execution": False,
                "read_only": True,
            }

        # getPool(address,address,uint24), with ABI-encoded arguments.
        calldata = (
            SELECTORS["getPool"]
            + _encode_address(token0)
            + _encode_address(token1)
            + _encode_uint(fee)
        )
        factory_result = call(
            "eth_call",
            [{"to": approved_factory, "data": calldata}, "latest"],
        )
        factory_pool = _word_address(factory_result)

        if factory_pool != pool:
            return {
                "status": "FACTORY_POOL_MISMATCH",
                "chain": chain,
                "pool": pool,
                "factory_pool": factory_pool,
                "factory": approved_factory,
                "pool_verified": False,
                "candidate_for_copy_trade": False,
                "execution": False,
                "read_only": True,
            }

        return {
            "status": "VERIFIED_UNISWAP_V3_POOL",
            "chain": chain,
            "chain_id": actual_chain_id,
            "protocol": "uniswap",
            "version": 3,
            "pool": pool,
            "factory": approved_factory,
            "token0": token0,
            "token1": token1,
            "fee": fee,
            "pool_verified": True,
            "candidate_for_copy_trade": False,
            "execution": False,
            "verification_method": "POOL_FACTORY_AND_FACTORY_GETPOOL",
            "read_only": True,
        }

    except Web3ProviderError:
        raise
    except (TypeError, ValueError, KeyError, IndexError) as exc:
        raise Web3ProviderError("Uniswap V3 pool verification failed validation.") from exc
