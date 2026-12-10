from __future__ import annotations

import os
import subprocess
import sys


class DesktopDeliveryError(RuntimeError):
    pass


def send(payload: dict) -> None:
    if sys.platform != "win32":
        raise DesktopDeliveryError("Windows desktop notifications require Windows")

    if os.environ.get("NEXUS_WINDOWS_NOTIFICATIONS", "").strip() != "1":
        raise DesktopDeliveryError("Windows desktop notifications are disabled")

    title = str(payload.get("title", "NEXUS AI"))[:120]
    message = str(payload.get("message", ""))[:1000]

    if not message.strip():
        raise DesktopDeliveryError("Notification message is empty")

    # Static PowerShell program; user-controlled content is passed only via
    # environment variables and XML-escaped before insertion.
    script = r'''
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$title = [System.Security.SecurityElement]::Escape($env:NEXUS_TOAST_TITLE)
$message = [System.Security.SecurityElement]::Escape($env:NEXUS_TOAST_MESSAGE)
$xmlText = "<toast><visual><binding template='ToastGeneric'><text>$title</text><text>$message</text></binding></visual></toast>"
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($xmlText)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("NEXUS AI")
$notifier.Show($toast)
'''

    env = os.environ.copy()
    env["NEXUS_TOAST_TITLE"] = title
    env["NEXUS_TOAST_MESSAGE"] = message

    try:
        result = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "RemoteSigned", "-Command", script,
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DesktopDeliveryError(
            f"Windows notification process failed: {type(exc).__name__}"
        ) from None

    if result.returncode != 0:
        raise DesktopDeliveryError("Windows toast notification failed")
