"""Authorized passive security reconnaissance adapter."""
import socket
from integrations.external_hub import ROOT, read_json, emit_event

ASSETS = ROOT / "data" / "security" / "authorized_assets.json"

def register_asset(hostname, authorization_reference, expires_at=None):
    host = str(hostname).strip().lower().rstrip(".")
    if not host or "/" in host or " " in host:
        raise ValueError("Provide a hostname, not a URL or network range.")
    if not authorization_reference:
        raise ValueError("An authorization reference is required.")
    data = read_json(ASSETS, {"assets": []})
    if any(x.get("hostname") == host for x in data["assets"]):
        return {"status": "EXISTS", "hostname": host}
    data["assets"].append({
        "hostname": host,
        "authorization_reference": str(authorization_reference),
        "expires_at": expires_at
    })
    from integrations.external_hub import write_json
    write_json(ASSETS, data)
    emit_event("security.asset_registered", {"hostname": host})
    return {"status": "SUCCESS", "hostname": host}

def passive_dns_lookup(hostname):
    host = str(hostname).strip().lower().rstrip(".")
    data = read_json(ASSETS, {"assets": []})
    asset = next((x for x in data["assets"] if x.get("hostname") == host), None)
    if not asset:
        return {"status": "BLOCKED", "message": "Asset is not registered as authorized."}
    try:
        addresses = sorted({x[4][0] for x in socket.getaddrinfo(host, None)})
    except OSError as exc:
        addresses = []
        error = str(exc)
    else:
        error = None
    result = {"status": "SUCCESS" if addresses else "NO_RESULT",
              "hostname": host, "addresses": addresses, "error": error}
    emit_event("security.passive_dns", result)
    return result
