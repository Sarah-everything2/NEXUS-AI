"""Optional dashboard routes for NEXUS external integrations."""
from integrations.external_hub.registry import external_integrations_status
from integrations.external_hub.notifications import get_external_notifications

def register_external_hub_routes(app):
    from fastapi import HTTPException

    @app.get("/api/external-integrations")
    async def external_integrations_endpoint():
        return external_integrations_status()

    @app.get("/api/external-integrations/notifications")
    async def external_notifications_endpoint(limit: int = 50):
        if limit < 1 or limit > 200:
            raise HTTPException(
                status_code=400,
                detail="limit must be 1..200"
            )
        return get_external_notifications(limit)
