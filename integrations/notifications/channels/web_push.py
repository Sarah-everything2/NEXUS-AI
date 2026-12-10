from __future__ import annotations

import json
import os

from integrations.notifications.store import (
    list_push_subscriptions,
    delete_push_subscription_by_id,
)


class WebPushError(RuntimeError):
    pass


def _configuration() -> tuple[str, str]:
    private_key = os.environ.get("NEXUS_WEBPUSH_VAPID_PRIVATE_KEY", "").strip()
    subject = os.environ.get(
        "NEXUS_WEBPUSH_VAPID_SUBJECT", ""
    ).strip()

    if not private_key or not subject:
        raise WebPushError("Web Push VAPID configuration is missing")

    if not (subject.startswith("mailto:") or subject.startswith("https://")):
        raise WebPushError("VAPID subject must be mailto: or HTTPS")

    return private_key, subject


def send_user(user_id: int, payload: dict) -> dict[str, int]:
    private_key, subject = _configuration()

    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        raise WebPushError(
            "pywebpush is not installed; install the pinned Web Push dependency"
        ) from None

    data = json.dumps(
        {
            "title": str(payload.get("title", "NEXUS AI"))[:120],
            "message": str(payload.get("message", ""))[:1000],
            "event_id": str(payload.get("event_id", ""))[:128],
            "category": str(payload.get("category", "system"))[:80],
        },
        separators=(",", ":"),
    )

    subscriptions = list_push_subscriptions(user_id)
    if not subscriptions:
        raise WebPushError("No browser push subscriptions are registered")

    delivered = 0
    expired = 0
    failures = 0

    for item in subscriptions:
        try:
            webpush(
                subscription_info=item["subscription"],
                data=data,
                vapid_private_key=private_key,
                vapid_claims={"sub": subject},
                ttl=3600,
                timeout=10,
            )
            delivered += 1
        except WebPushException as exc:
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)

            # 404/410 means the browser subscription is no longer valid.
            if status in (404, 410):
                delete_push_subscription_by_id(item["id"])
                expired += 1
            else:
                failures += 1
        except Exception:
            failures += 1

    if delivered == 0 and failures:
        raise WebPushError(
            f"Web Push delivery failed for {failures} subscription(s)"
        )

    return {
        "delivered": delivered,
        "expired": expired,
        "failed": failures,
    }
