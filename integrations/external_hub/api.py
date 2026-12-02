"""NEXUS external integration API routes."""
from fastapi import APIRouter, HTTPException
from integrations.external_hub.registry import external_integrations_status
from integrations.external_hub.notifications import get_external_notifications
from integrations.external_hub.transaction_intents import list_transaction_intents
from integrations.external_hub.copy_trading import (
    list_copy_wallets, list_copy_observations
)
from integrations.external_hub.service_status import (
    nexus_mining_integration_status, nexus_spiderfoot_status
)

router = APIRouter(prefix="/api/nexus", tags=["NEXUS integrations"])

@router.get("/integrations")
async def integrations_status():
    return external_integrations_status()

@router.get("/notifications")
async def notifications(limit: int = 50):
    if limit < 1 or limit > 200:
        raise HTTPException(status_code=400, detail="limit must be 1..200")
    return get_external_notifications(limit)

@router.get("/transaction-intents")
async def transaction_intents(limit: int = 50):
    return list_transaction_intents(limit)

@router.get("/copy-wallets")
async def copy_wallets():
    return list_copy_wallets()

@router.get("/copy-observations")
async def copy_observations(limit: int = 50):
    return list_copy_observations(limit)

@router.get("/mining")
async def mining_status():
    return nexus_mining_integration_status()

@router.get("/spiderfoot")
async def spiderfoot_status():
    return nexus_spiderfoot_status()
