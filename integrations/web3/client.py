"""Bounded, read-only Web3 provider client.

No wallet signing, private-key handling, or transaction submission.
Provider URLs are fixed in code to prevent arbitrary URL/SSRF access.
"""
import re
import httpx


CHAINS = {
    "solana": {
        "rpc": "https://api.mainnet-beta.solana.com",
        "kind": "solana",
        "dex_chain_id": "solana",
    },
    "bnb": {
        "rpc": "https://bsc-dataseed.binance.org",
        "kind": "evm",
        "expected_chain_id": 56,
        "dex_chain_id": "bsc",
    },
    "ethereum": {
        "rpc": "https://ethereum-rpc.publicnode.com",
        "kind": "evm",
        "expected_chain_id": 1,
        "dex_chain_id": "ethereum",
    },
    "base": {
        "rpc": "https://mainnet.base.org",
        "kind": "evm",
        "expected_chain_id": 8453,
        "dex_chain_id": "base",
    },
}


from integrations.web3.provider_registry import resolve_rpc_config


class _ProviderAwareChains(dict):
    """Resolve the RPC endpoint at lookup time, preserving existing config shape."""

    def __getitem__(self, chain):
        config = dict(super().__getitem__(chain))
        selected = resolve_rpc_config(chain, config["rpc"])
        config["rpc"] = selected["url"]
        return config

    def get(self, chain, default=None):
        try:
            return self[chain]
        except KeyError:
            return default


CHAINS = _ProviderAwareChains(CHAINS)

FALLBACK_RPC_AFTER_403 = {
    "ethereum": "https://ethereum-rpc.publicnode.com",
    "base": "https://mainnet.base.org",
}

DEXSCREENER_TOKEN_URL = "https://api.dexscreener.com/latest/dex/tokens/"
MAX_RESPONSE_BYTES = 256_000
TIMEOUT = httpx.Timeout(12.0, connect=5.0)


class Web3ProviderError(RuntimeError):
    """Sanitized provider/request failure."""


def _bounded_request(method, url, *, json_body=None):
    try:
        with httpx.Client(
            timeout=TIMEOUT,
            follow_redirects=False,
            verify=True,
            trust_env=False,
            headers={"Accept": "application/json", "User-Agent": "NEXUS-AI-Web3/0.1"},
        ) as client:
            with client.stream(method, url, json=json_body) as response:
                if response.status_code < 200 or response.status_code >= 300:
                    raise Web3ProviderError(
                        f"Provider returned HTTP {response.status_code}."
                    )

                declared = response.headers.get("content-length")
                if declared:
                    try:
                        if int(declared) > MAX_RESPONSE_BYTES:
                            raise Web3ProviderError("Provider response exceeded size limit.")
                    except ValueError:
                        raise Web3ProviderError("Provider returned an invalid response length.")

                chunks = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        raise Web3ProviderError("Provider response exceeded size limit.")
                    chunks.append(chunk)

        import json
        return json.loads(b"".join(chunks).decode("utf-8"))

    except Web3ProviderError:
        raise
    except Exception:
        # Do not expose URLs, response bodies, credentials, or internal exceptions.
        raise Web3ProviderError("Web3 provider request failed.") from None


def chain_health(chain):
    if not isinstance(chain, str) or chain.lower() not in CHAINS:
        raise ValueError("Unsupported chain. Choose solana, bnb, ethereum, or base.")

    chain = chain.lower()
    config = CHAINS[chain]

    if config["kind"] == "solana":
        payload = {"jsonrpc": "2.0", "id": 1, "method": "getHealth", "params": []}
    else:
        payload = {"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}

    provider_used = "configured_provider"

    try:
        result = _bounded_request("POST", config["rpc"], json_body=payload)

    except Web3ProviderError as exc:
        # Only retry Ethereum/Base when the configured provider explicitly
        # rejects the request with HTTP 403. Never retry arbitrary failures.
        fallback = FALLBACK_RPC_AFTER_403.get(chain)

        if fallback is None or "HTTP 403" not in str(exc):
            raise

        result = _bounded_request("POST", fallback, json_body=payload)
        provider_used = "public_fallback_after_403"

    if not isinstance(result, dict) or result.get("error") or result.get("id") != 1:
        raise Web3ProviderError("Chain RPC did not return a valid health response.")

    value = result.get("result")

    if config["kind"] == "solana":
        healthy = value == "ok"
        reported_chain_id = None
    else:
        expected = config["expected_chain_id"]
        try:
            reported_chain_id = int(value, 16) if isinstance(value, str) else None
        except ValueError:
            reported_chain_id = None
        healthy = reported_chain_id == expected

    return {
        "chain": chain,
        "status": "HEALTHY" if healthy else "UNAVAILABLE",
        "expected_chain_id": config.get("expected_chain_id"),
        "reported_chain_id": reported_chain_id,
        "rpc_method": payload["method"],
        "provider_used": provider_used,
        "read_only": True,
    }


def _validate_token_address(chain, address):
    if not isinstance(address, str) or not address or len(address) > 64:
        raise ValueError("A valid token address is required.")

    if address.strip() != address:
        raise ValueError("Token address must not contain surrounding whitespace.")

    if chain == "solana":
        if not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", address):
            raise ValueError("Invalid Solana token address format.")
    elif not re.fullmatch(r"0x[a-fA-F0-9]{40}", address):
        raise ValueError("Invalid EVM token address format.")




def _web3_safe_text(value, limit=120):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    return value[:limit]


def _web3_safe_number(value):
    import math
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _web3_pair_matches_token(chain, pair, token_address):
    if not isinstance(pair, dict):
        return False

    target = token_address if chain == "solana" else token_address.lower()

    for key in ("baseToken", "quoteToken"):
        token = pair.get(key)
        if not isinstance(token, dict):
            continue
        address = token.get("address")
        if not isinstance(address, str):
            continue
        candidate = address if chain == "solana" else address.lower()
        if candidate == target:
            return True
    return False


def _web3_safe_market_url(value):
    from urllib.parse import urlsplit
    if not isinstance(value, str) or len(value) > 500:
        return None
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme != "https"
            or not (host == "dexscreener.com" or host.endswith(".dexscreener.com"))
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        return value
    except Exception:
        return None


def token_market(chain, token_address):
    if not isinstance(chain, str) or chain.lower() not in CHAINS:
        raise ValueError("Unsupported chain. Choose solana, bnb, ethereum, or base.")

    chain = chain.lower()
    config = CHAINS[chain]
    _validate_token_address(chain, token_address)

    from urllib.parse import quote
    url = DEXSCREENER_TOKEN_URL + quote(token_address, safe="")
    payload = _bounded_request("GET", url)

    if not isinstance(payload, dict):
        raise Web3ProviderError("Web3 provider returned invalid market data.")

    pairs = payload.get("pairs", [])
    if not isinstance(pairs, list):
        raise Web3ProviderError("Web3 provider returned invalid market data.")

    normalized = []
    # Bound processing even if a provider returns an unexpectedly large list.
    for pair in pairs[:100]:
        if not isinstance(pair, dict):
            continue
        if str(pair.get("chainId", "")).lower() != config["dex_chain_id"]:
            continue
        if not _web3_pair_matches_token(chain, pair, token_address):
            continue

        base_token = pair.get("baseToken")
        if not isinstance(base_token, dict):
            base_token = {}

        liquidity = pair.get("liquidity")
        volume = pair.get("volume")
        if not isinstance(liquidity, dict):
            liquidity = {}
        if not isinstance(volume, dict):
            volume = {}

        normalized_pair = {
            "pair_address": _web3_safe_text(pair.get("pairAddress"), 100),
            "dex": _web3_safe_text(pair.get("dexId"), 80),
            "base_token": _web3_safe_text(base_token.get("name"), 100),
            "base_symbol": _web3_safe_text(base_token.get("symbol"), 32),
            "price_usd": _web3_safe_number(pair.get("priceUsd")),
            "liquidity_usd": _web3_safe_number(liquidity.get("usd")),
            "volume_24h_usd": _web3_safe_number(volume.get("h24")),
            "market_url": _web3_safe_market_url(pair.get("url")),
        }

        # price_usd is explicitly USD-denominated, so the evidence quote
        # asset is USD rather than an assumed pair quote-token denomination.
        normalized_pair["market_evidence"] = None
        price = normalized_pair["price_usd"]

        if isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0:
            from datetime import datetime, timezone
            from integrations.trading_intelligence.market_data import (
                normalize_market_observation,
            )

            normalized_pair["market_evidence"] = normalize_market_observation({
                "chain": chain,
                "base_asset": token_address,
                "quote_asset": "USD",
                "source": "DexScreener",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "price": price,
                "liquidity_usd": normalized_pair["liquidity_usd"],
                "volume_24h_usd": normalized_pair["volume_24h_usd"],
            })

        normalized.append(normalized_pair)

        if len(normalized) >= 10:
            break

    return {
        "chain": chain,
        "token_address": token_address,
        "pairs_found": len(normalized),
        "pairs": normalized,
        "source": "DexScreener",
        "read_only": True,
        "warning": "Market data is third-party information, not a verified execution quote.",
    }
