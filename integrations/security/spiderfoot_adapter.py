"""SpiderFoot status adapter with loopback-only HTTP support."""
import json
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import URLError, HTTPError



class _NoRedirectHandler(HTTPRedirectHandler):
    """Prevent SpiderFoot status checks from following HTTP redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

CONFIG = Path(__file__).resolve().parents[2] / "config" / "spiderfoot.json"

def spiderfoot_status():
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {"status": "CONFIG_ERROR", "reason": str(exc)[:200]}

    if cfg.get("enabled") is not True:
        return {"status": "DISABLED"}

    url = str(cfg.get("base_url", "")).strip()
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        is_loopback = host.lower() == "localhost"
        try:
            is_loopback = is_loopback or ipaddress.ip_address(host).is_loopback
        except ValueError:
            pass

        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and is_loopback
        ):
            return {
                "status": "BLOCKED",
                "reason": "HTTPS required except for loopback HTTP."
            }

        if not parsed.hostname or parsed.username or parsed.password:
            return {"status": "BLOCKED", "reason": "Invalid service URL."}

        req = Request(
            url.rstrip("/") + "/",
            headers={"User-Agent": "NEXUS-AI"}
        )
        opener = build_opener(_NoRedirectHandler())
        with opener.open(
            req,
            timeout=min(30, max(3, int(cfg.get("timeout_seconds", 15))))
        ) as response:
            return {
                "status": "REACHABLE",
                "http_status": response.status,
                "local_only": is_loopback,
                "active_scans_allowed": cfg.get("allow_active_scans") is True
            }

    except (URLError, HTTPError, TimeoutError, OSError, ValueError) as exc:
        return {"status": "UNAVAILABLE", "reason": str(exc)[:250]}
