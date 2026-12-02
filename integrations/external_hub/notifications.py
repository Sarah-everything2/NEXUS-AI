"""Shared NEXUS integration notification feed."""
from integrations.external_hub.tools import nexus_external_events

def get_external_notifications(limit=50):
    result = nexus_external_events(limit)
    notifications = []

    for event in result.get("events", []):
        event_type = event.get("type", "integration.event")
        details = event.get("details", {})

        notifications.append({
            "timestamp": event.get("timestamp"),
            "category": event_type.split(".")[0],
            "event": event_type,
            "message": str(details)[:500]
        })

    return {
        "status": "SUCCESS",
        "notifications": notifications
    }
