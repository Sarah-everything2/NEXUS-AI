"""NEXUS external tools exported to the central tool registry."""
from integrations.external_hub.registry import external_integrations_status
from integrations.external_hub.exchange_bridge import exchange_status
from integrations.external_hub.solana_bridge import (
    validate_solana_address, validate_solana_transfer
)
from integrations.external_hub.web3_bridge import validate_transaction
from integrations.security.passive import register_asset, passive_dns_lookup
from integrations.airdrop.tracker import (
    list_opportunities, add_opportunity, verify_claim_readiness
)
from integrations.trading_intelligence.crypto_sentinel import analyze_launch
from integrations.external_hub import ROOT, emit_event
from pathlib import Path
import json

def nexus_external_status():
    return external_integrations_status()

def nexus_exchange_status():
    return exchange_status()

def nexus_solana_address_validate(address):
    return validate_solana_address(address)

def nexus_solana_transfer_validate(source, destination, lamports):
    return validate_solana_transfer(source, destination, lamports)

def nexus_evm_transaction_validate(chain_id, sender, to, value_wei=0, data="0x"):
    return validate_transaction(chain_id, sender, to, value_wei, data)

def nexus_security_register_asset(hostname, authorization_reference, expires_at=None):
    return register_asset(hostname, authorization_reference, expires_at)

def nexus_security_passive_dns(hostname):
    return passive_dns_lookup(hostname)

def nexus_airdrop_list():
    return list_opportunities()

def nexus_airdrop_add(name, project_url, eligibility_notes="", deadline=None,
                      claim_url=None, chain=None):
    return add_opportunity(name, project_url, eligibility_notes, deadline,
                           claim_url, chain)

def nexus_airdrop_claim_review(name):
    return verify_claim_readiness(name)

def nexus_crypto_sentinel_analyze(launch_data):
    return analyze_launch(launch_data)

def nexus_external_events(limit=50):
    path = ROOT / "data" / "external_hub" / "events.jsonl"
    if not path.exists():
        return {"status": "SUCCESS", "events": []}
    try:
        count = max(1, min(int(limit), 200))
    except (ValueError, TypeError):
        count = 50
    lines = path.read_text(encoding="utf-8").splitlines()[-count:]
    events = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return {"status": "SUCCESS", "events": events}

EXTERNAL_TOOLS = {
    "nexus_external_status": nexus_external_status,
    "nexus_exchange_status": nexus_exchange_status,
    "nexus_solana_address_validate": nexus_solana_address_validate,
    "nexus_solana_transfer_validate": nexus_solana_transfer_validate,
    "nexus_evm_transaction_validate": nexus_evm_transaction_validate,
    "nexus_security_register_asset": nexus_security_register_asset,
    "nexus_security_passive_dns": nexus_security_passive_dns,
    "nexus_airdrop_list": nexus_airdrop_list,
    "nexus_airdrop_add": nexus_airdrop_add,
    "nexus_airdrop_claim_review": nexus_airdrop_claim_review,
    "nexus_crypto_sentinel_analyze": nexus_crypto_sentinel_analyze,
    "nexus_external_events": nexus_external_events
}

# NEXUS_EXTERNAL_WORKFLOW_TOOLS
from integrations.external_hub.transaction_intents import (
    create_transaction_intent,
    list_transaction_intents,
    approve_transaction_intent
)
from integrations.external_hub.copy_trading import (
    register_copy_wallet,
    list_copy_wallets,
    record_copy_observation,
    list_copy_observations
)
from integrations.external_hub.service_status import (
    nexus_mining_integration_status,
    nexus_spiderfoot_status
)

EXTERNAL_TOOLS.update({
    "nexus_transaction_intent_create": create_transaction_intent,
    "nexus_transaction_intents_list": list_transaction_intents,
    "nexus_transaction_intent_approve": approve_transaction_intent,
    "nexus_copy_wallet_register": register_copy_wallet,
    "nexus_copy_wallets_list": list_copy_wallets,
    "nexus_copy_observation_record": record_copy_observation,
    "nexus_copy_observations_list": list_copy_observations,
    "nexus_mining_integration_status": nexus_mining_integration_status,
    "nexus_spiderfoot_status": nexus_spiderfoot_status
})
# END_NEXUS_EXTERNAL_WORKFLOW_TOOLS

# NEXUS_PUBLIC_MARKET_DATA_TOOLS
from integrations.external_hub.market_data import (
    list_supported_exchanges, fetch_public_ticker
)

EXTERNAL_TOOLS.update({
    "nexus_exchange_list": list_supported_exchanges,
    "nexus_exchange_public_ticker": fetch_public_ticker
})
# END_NEXUS_PUBLIC_MARKET_DATA_TOOLS
