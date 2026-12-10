from __future__ import annotations

import importlib.util
import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from dashboard.auth_routes import current_user, verify_csrf
from integrations.notifications import store

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadRequest(StrictModel):
    notification_id: int = Field(gt=0)


class PreferenceRequest(StrictModel):
    category: str = Field(min_length=1, max_length=80)
    channel: str = Field(min_length=1, max_length=40)
    enabled: bool


class PushSubscriptionRequest(StrictModel):
    subscription: dict[str, Any]


class PushUnsubscribeRequest(StrictModel):
    endpoint: str | None = Field(default=None, max_length=2048)
    subscription_id: int | None = Field(default=None, gt=0)


def _user_id(user: dict[str, Any]) -> int:
    try:
        value = user["id"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError
        return value
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid session user.") from None


def _public_push_configuration() -> dict[str, Any]:
    public_key = os.environ.get("NEXUS_WEBPUSH_VAPID_PUBLIC_KEY", "").strip()
    private_key = os.environ.get("NEXUS_WEBPUSH_VAPID_PRIVATE_KEY", "").strip()
    subject = os.environ.get("NEXUS_WEBPUSH_VAPID_SUBJECT", "").strip()

    installed = importlib.util.find_spec("pywebpush") is not None
    configured = bool(public_key and private_key and subject and installed)

    return {
        "enabled": configured,
        "public_key": public_key if configured else None,
        "dependency_installed": installed,
        "vapid_configured": bool(public_key and private_key and subject),
    }


@router.get("")
def get_notifications(
    user=Depends(current_user),
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = False,
):
    user_id = _user_id(user)

    try:
        items = store.list_notifications(
            user_id, limit=limit, unread_only=unread_only
        )
        unread = store.list_notifications(
            user_id, limit=200, unread_only=True
        )
        return {
            "notifications": items,
            "unread_count": len(unread),
            "preferences": store.get_preferences(user_id),
            "delivery_status": store.outbox_status(user_id),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/read")
def mark_notification_read(
    body: ReadRequest,
    user=Depends(current_user),
    _csrf=Depends(verify_csrf),
):
    try:
        changed = store.mark_read(
            _user_id(user), body.notification_id
        )
        if not changed:
            raise HTTPException(
                status_code=404,
                detail="Notification not found or already read.",
            )
        return {"status": "READ"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/preferences")
def update_notification_preference(
    body: PreferenceRequest,
    user=Depends(current_user),
    _csrf=Depends(verify_csrf),
):
    try:
        store.set_preference(
            _user_id(user),
            body.category,
            body.channel,
            body.enabled,
        )
        return {"status": "UPDATED"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/push/config")
def get_push_configuration(user=Depends(current_user)):
    _user_id(user)
    return _public_push_configuration()


@router.post("/push/subscriptions")
def register_push_subscription(
    body: PushSubscriptionRequest,
    user=Depends(current_user),
    _csrf=Depends(verify_csrf),
):
    config = _public_push_configuration()
    if not config["enabled"]:
        raise HTTPException(
            status_code=503,
            detail="Browser push is not configured on this NEXUS installation.",
        )

    try:
        store.save_push_subscription(
            _user_id(user), body.subscription
        )
        return {"status": "SUBSCRIBED"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/push/unsubscribe")
def unregister_push_subscription(
    body: PushUnsubscribeRequest,
    user=Depends(current_user),
    _csrf=Depends(verify_csrf),
):
    if (body.endpoint is None) == (body.subscription_id is None):
        raise HTTPException(
            status_code=400,
            detail="Provide exactly one endpoint or subscription_id.",
        )

    try:
        deleted = store.delete_push_subscription(
            _user_id(user),
            endpoint=body.endpoint,
            subscription_id=body.subscription_id,
        )
        return {"status": "UNSUBSCRIBED" if deleted else "NOT_FOUND"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
