import hashlib
import json
import secrets
import time

from tools.approval import approve_tool_call


_CAPABILITY_TTL_SECONDS = 90
_ISSUER = object()
_ACTIVE_CAPABILITIES = {}


class _MCPApprovalCapability:
    __slots__ = ("_nonce",)

    def __init__(self, issuer, nonce):
        if issuer is not _ISSUER:
            raise PermissionError("MCP approval capabilities cannot be constructed directly.")
        self._nonce = nonce


def _fingerprint(value):
    try:
        encoded = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        raise ValueError("MCP approval context must be JSON serializable.")
    return hashlib.sha256(encoded).hexdigest()


def issue_mcp_approval(operation, server_name, config, tool_name=None, arguments=None):
    if operation not in ("list_tools", "call_tool"):
        raise ValueError("Unsupported MCP approval operation.")
    if not isinstance(server_name, str) or not server_name:
        raise ValueError("A valid MCP server name is required.")
    if not isinstance(config, dict):
        raise ValueError("MCP server configuration must be an object.")
    if operation == "call_tool":
        if not isinstance(tool_name, str) or not tool_name:
            raise ValueError("A valid MCP tool name is required.")
        if not isinstance(arguments, dict):
            raise ValueError("MCP arguments must be an object.")

    now = time.monotonic()
    expired = [
        nonce for nonce, record in _ACTIVE_CAPABILITIES.items()
        if now >= record["expires_at"]
    ]
    for nonce in expired:
        _ACTIVE_CAPABILITIES.pop(nonce, None)

    approval_name = "mcp_list_tools" if operation == "list_tools" else "mcp_call_tool"
    approval_details = (
        {"server": server_name}
        if operation == "list_tools"
        else {
            "server": server_name,
            "tool": tool_name,
            "argument_keys": sorted(str(key) for key in arguments),
        }
    )

    if not approve_tool_call(approval_name, approval_details):
        return None

    context = {
        "operation": operation,
        "server": server_name,
        "config": _fingerprint(config),
        "tool": tool_name,
        "arguments": _fingerprint(arguments or {}),
    }

    nonce = secrets.token_urlsafe(32)
    _ACTIVE_CAPABILITIES[nonce] = {
        "context": context,
        "expires_at": now + _CAPABILITY_TTL_SECONDS,
    }
    return _MCPApprovalCapability(_ISSUER, nonce)


def consume_mcp_approval(
    capability, operation, server_name, config, tool_name=None, arguments=None
):
    if not isinstance(capability, _MCPApprovalCapability):
        raise PermissionError("A valid MCP approval capability is required.")

    record = _ACTIVE_CAPABILITIES.pop(capability._nonce, None)
    if record is None:
        raise PermissionError("MCP approval capability is invalid or already used.")

    if time.monotonic() >= record["expires_at"]:
        raise PermissionError("MCP approval capability has expired.")

    expected = {
        "operation": operation,
        "server": server_name,
        "config": _fingerprint(config),
        "tool": tool_name,
        "arguments": _fingerprint(arguments or {}),
    }
    if record["context"] != expected:
        raise PermissionError("MCP approval capability does not match this request.")

    return True
