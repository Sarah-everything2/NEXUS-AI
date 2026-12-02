"""SpiderFoot external service status adapter."""
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

CONFIG = Path(__file__).resolve().parents[2] / "config" / "spiderfoot.json"

def spiderfoot_status():
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {
            "status": "CONFIG_ERROR",
            "reason": str(exc)[:200]
        }

    if cfg.get("enabled") is not True:
        return {
            "status": "DISABLED",
            "message": "SpiderFoot service is not enabled."
        }

    url = str(cfg.get("base_url", ""))

    if not url.startswith("https://"):
        return {
            "status": "BLOCKED",
            "reason": "HTTPS service URL required."
        }

    try:
        req = Request(
            url.rstrip("/") + "/",
            headers={"User-Agent": "NEXUS-AI"}
        )

        with urlopen(
            req,
            timeout=min(30, max(3, int(cfg.get("timeout_seconds", 15))))
        ) as response:
            return {
                "status": "REACHABLE",
                "http_status": response.status
            }

    except (URLError, HTTPError, TimeoutError, OSError) as exc:
        return {
            "status": "UNAVAILABLE",
            "reason": str(exc)[:250]
        }
