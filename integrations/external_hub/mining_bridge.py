"""Read-only bridge to the existing NEXUS mining registry."""
def mining_registry_status():
    try:
        from integrations.mining.registry import MinerRegistry
        registry = MinerRegistry()
        return {"status": "AVAILABLE", "registry_type": type(registry).__name__}
    except Exception as exc:
        return {"status": "NOT_CONNECTED", "reason": str(exc)[:250],
                "note": "Existing mining implementation was not modified."}
