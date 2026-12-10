from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlparse

import httpx


TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_MESSAGE = 2000


class DeliveryError(RuntimeError):
    pass


def _text(payload: dict) -> tuple[str, str]:
    title = str(payload.get("title", "NEXUS AI"))[:160]
    message = str(payload.get("message", ""))[:MAX_MESSAGE]
    if not message.strip():
        raise DeliveryError("Notification message is empty")
    return title, message


def _post(url: str, **kwargs) -> None:
    try:
        with httpx.Client(
            timeout=TIMEOUT,
            follow_redirects=False,
            verify=True,
        ) as client:
            response = client.post(url, **kwargs)
            if response.status_code < 200 or response.status_code >= 300:
                raise DeliveryError(
                    f"Provider returned HTTP {response.status_code}"
                )
    except DeliveryError:
        raise
    except httpx.HTTPError as exc:
        raise DeliveryError(f"Provider connection failed: {type(exc).__name__}") from None


def telegram(payload: dict) -> None:
    token = os.environ.get("NEXUS_TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("NEXUS_TELEGRAM_CHAT_ID", "").strip()

    if not token or not chat_id:
        raise DeliveryError("Telegram is not configured")

    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token):
        raise DeliveryError("Telegram bot token format is invalid")

    title, message = _text(payload)
    url = f"https://api.telegram.org/bot{token}/sendMessage"

    _post(
        url,
        json={
            "chat_id": chat_id,
            "text": f"{title}\n\n{message}",
            "disable_web_page_preview": True,
        },
    )


def discord(payload: dict) -> None:
    webhook = os.environ.get("NEXUS_DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        raise DeliveryError("Discord is not configured")

    parsed = urlparse(webhook)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"discord.com", "discordapp.com"}
        or not re.fullmatch(r"/api/webhooks/[0-9]+/[A-Za-z0-9._-]+", parsed.path)
        or parsed.query
        or parsed.fragment
        or parsed.username
        or parsed.password
    ):
        raise DeliveryError("Discord webhook URL is invalid")

    title, message = _text(payload)
    _post(webhook, json={"content": f"**{title}**\n{message}"})


def _validate_ntfy_base(base: str) -> str:
    parsed = urlparse(base)

    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise DeliveryError("ntfy base URL must be a valid HTTPS origin")

    host = parsed.hostname.lower()

    try:
        address = ipaddress.ip_address(host)
        if not address.is_global:
            raise DeliveryError("Private ntfy IP addresses are not permitted")
    except ValueError:
        allowed = {
            item.strip().lower()
            for item in os.environ.get(
                "NEXUS_NTFY_ALLOWED_HOSTS", ""
            ).split(",")
            if item.strip()
        }
        if host != "ntfy.sh" and host not in allowed:
            raise DeliveryError(
                "Custom ntfy host requires NEXUS_NTFY_ALLOWED_HOSTS approval"
            )

    if parsed.port not in (None, 443):
        raise DeliveryError("ntfy must use HTTPS port 443")

    return f"https://{host}"


def ntfy(payload: dict) -> None:
    topic = os.environ.get("NEXUS_NTFY_TOPIC", "").strip()
    if not topic or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", topic):
        raise DeliveryError("ntfy topic is missing or invalid")

    base = _validate_ntfy_base(
        os.environ.get("NEXUS_NTFY_BASE_URL", "https://ntfy.sh").strip()
    )
    token = os.environ.get("NEXUS_NTFY_TOKEN", "").strip()

    title, message = _text(payload)
    headers = {"Title": title}

    if token:
        if len(token) > 512 or "\r" in token or "\n" in token:
            raise DeliveryError("ntfy token is invalid")
        headers["Authorization"] = f"Bearer {token}"

    _post(f"{base}/{topic}", content=message.encode("utf-8"), headers=headers)
