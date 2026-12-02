"""Status adapters for existing NEXUS services."""
from integrations.external_hub.mining_bridge import mining_registry_status
from integrations.security.spiderfoot_adapter import spiderfoot_status

def nexus_mining_integration_status():
    return mining_registry_status()

def nexus_spiderfoot_status():
    return spiderfoot_status()
