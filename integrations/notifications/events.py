from __future__ import annotations

from typing import Any, Iterable

from integrations.notifications.store import create_notification


def publish_notification(
    user_id: int,
    category: str,
    title: str,
    message: str,
    *,
    event_id: str | None = None,
    payload: dict[str, Any] | None = None,
    channels: Iterable[str] = (
        "dashboard", "desktop", "telegram", "discord", "ntfy", "web_push"
    ),
) -> dict[str, Any]:
    """Publish a user-scoped event; only opted-in channels are queued."""
    return create_notification(
        user_id,
        category,
        title,
        message,
        event_id=event_id,
        payload=payload,
        channels=channels,
    )


def publish_football_event(
    user_id: int,
    title: str,
    message: str,
    *,
    event_id: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return publish_notification(
        user_id, "football", title, message,
        event_id=event_id, payload=payload,
    )


def publish_aviator_event(
    user_id: int,
    title: str,
    message: str,
    *,
    event_id: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return publish_notification(
        user_id, "aviator", title, message,
        event_id=event_id, payload=payload,
    )


def publish_system_event(
    user_id: int,
    title: str,
    message: str,
    *,
    event_id: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return publish_notification(
        user_id, "system", title, message,
        event_id=event_id, payload=payload,
    )
