"""Read-only Web3 tools registered with NEXUS CORE."""
from integrations.web3.client import CHAINS, chain_health, token_market
from integrations.web3.provider_registry import get_provider_status


def web3_status():
    return {
        "subsystem": "NEXUS Web3 Intelligence",
        "supported_chains": list(CHAINS.keys()),
        "rpc_providers": get_provider_status(),
        "available_tools": [
            "web3_status", "web3_chain_health", "web3_token_market", "web3_chain_head", "web3_scan_evm_events", "web3_scan_solana_events"
        ],
        "execution": {
            "research": "available",
            "autonomous_read_only": "governed by CORE policy and role permissions",
            "paper_trading": "not implemented in this foundation patch",
            "live_trading": "not implemented; no signer or transaction executor",
        },
        "private_keys_handled": False,
        "transaction_submission": False,
    }


def web3_chain_health(chain):
    return chain_health(chain)


def web3_token_market(chain, token_address):
    return token_market(chain, token_address)


from integrations.web3.events import chain_head

def web3_chain_head(chain):
    return chain_head(chain)


from integrations.web3.evm_scanner import scan_evm_events

def web3_scan_evm_events(
    chain, stream, addresses, topics,
    start_block=None, max_blocks=100,
    confirmations=3, max_logs=200
):
    return scan_evm_events(
        chain, stream, addresses, topics,
        start_block=start_block,
        max_blocks=max_blocks,
        confirmations=confirmations,
        max_logs=max_logs,
    )


from integrations.web3.solana_scanner import scan_solana_events

def web3_scan_solana_events(address, stream, max_signatures=100):
    return scan_solana_events(
        address, stream, max_signatures=max_signatures
    )
