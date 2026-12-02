"""Credential-aware RPC provider selection for NEXUS Web3."""
from urllib.parse import quote
import keyring

SERVICE = "NEXUS-AI-WEB3"

def _credential(account):
    try:
        value = keyring.get_password(SERVICE, account)
    except Exception:
        return None
    return value.strip() if isinstance(value, str) and value.strip() else None

def resolve_rpc_config(chain, fallback):
    chain = str(chain).lower()

    if chain in ("ethereum", "base"):
        token = (
            _credential(f"ANKR_API_KEY_{chain.upper()}")
            or _credential("ANKR_API_KEY")
        )
        if token and len(token) <= 256 and not any(c.isspace() for c in token):
            slug = {"ethereum": "eth", "base": "base"}[chain]
            return {
                "url": f"https://rpc.ankr.com/{slug}/{quote(token, safe='')}",
                "provider": "ankr",
                "credential_configured": True,
            }

    # BNB is deliberately separate until its Ankr endpoint passes validation.
    if chain == "bnb":
        token = _credential("ANKR_API_KEY_BNB")
        if token and len(token) <= 256 and not any(c.isspace() for c in token):
            return {
                "url": f"https://rpc.ankr.com/bsc/{quote(token, safe='')}",
                "provider": "ankr",
                "credential_configured": True,
            }

    if chain == "solana":
        token = _credential("ALCHEMY_API_KEY")
        if token and len(token) <= 256 and not any(c.isspace() for c in token):
            return {
                "url": (
                    "https://solana-mainnet.g.alchemy.com/v2/"
                    + quote(token, safe="")
                ),
                "provider": "alchemy",
                "credential_configured": True,
            }

    return {
        "url": fallback,
        "provider": "public_fallback",
        "credential_configured": False,
    }

def get_provider_status():
    defaults = {
        "ethereum": "https://ethereum-rpc.publicnode.com",
        "bnb": "https://bsc-dataseed.binance.org",
        "base": "https://mainnet.base.org",
        "solana": "https://api.mainnet-beta.solana.com",
    }
    output = {}
    for chain, fallback in defaults.items():
        result = resolve_rpc_config(chain, fallback)
        output[chain] = {
            "provider": result["provider"],
            "credential_configured": result["credential_configured"],
            "endpoint": "configured",
        }
    return output
