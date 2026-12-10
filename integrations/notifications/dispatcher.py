from __future__ import annotations

from integrations.notifications.store import claim_outbox, complete_delivery
from integrations.notifications.channels import desktop, http_channels, web_push


ADAPTERS = {
    "desktop": desktop.send,
    "telegram": http_channels.telegram,
    "discord": http_channels.discord,
    "ntfy": http_channels.ntfy,
}


def dispatch_once(limit: int = 20) -> dict[str, int]:
    """Deliver one batch. Each channel job is isolated from the others."""
    jobs = claim_outbox(limit=limit)
    result = {
        "claimed": len(jobs),
        "delivered": 0,
        "retry_scheduled": 0,
        "failed": 0,
    }

    for job in jobs:
        if job["channel"] == "web_push":
            try:
                web_push.send_user(job["user_id"], job["payload"])
            except Exception as exc:
                complete_delivery(job["id"], lease_token=job["lease_token"],
                    success=False,
                    error=f"{type(exc).__name__}: Web Push delivery failed",
                )
                result["retry_scheduled"] += 1
            else:
                complete_delivery(job["id"], lease_token=job["lease_token"], success=True)
                result["delivered"] += 1
            continue

        adapter = ADAPTERS.get(job["channel"])

        if adapter is None:
            complete_delivery(job["id"], lease_token=job["lease_token"],
                success=False,
                error="No adapter registered for this channel",
            )
            result["failed"] += 1
            continue

        try:
            adapter(job["payload"])
        except Exception as exc:
            complete_delivery(job["id"], lease_token=job["lease_token"],
                success=False,
                error=f"{type(exc).__name__}: delivery failed",
            )
            result["retry_scheduled"] += 1
        else:
            complete_delivery(job["id"], lease_token=job["lease_token"], success=True)
            result["delivered"] += 1

    return result
