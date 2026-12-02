"""Central risk-based governance for dynamically registered NEXUS tools.

A tool is eligible for autonomous use only when its live registry entry carries
explicit low-risk metadata, the current account permits it, and the autonomy
policy and emergency-stop checks all pass. Missing metadata fails closed.
"""


_AUTONOMOUS_BLOCKED_CAPABILITY_FRAGMENTS = (
    "filesystem.write",
    "filesystem.delete",
    "financial",
    "transaction.submit",
    "wallet.sign",
    "trade.execute",
    "order.submit",
    "process.control",
    "mining.execute",
    "credential",
    "account.modify",
    "social.publish",
    "external.write",
    "contract.write",
    "mcp.execute",
    "upload",
    "deploy",
)


def _load_policy():
    import json
    from pathlib import Path

    policy_path = Path(__file__).resolve().parents[1] / "config" / "autonomy_policy.json"
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if not isinstance(policy, dict):
        raise ValueError("Autonomy policy must be an object.")
    return policy


def _authorize_with_policy(agent, tool_name, policy):
    if not isinstance(tool_name, str) or not tool_name.strip():
        return False, "A valid registered tool name is required."

    from tools.manager import get_available_tools, get_tool_metadata

    if tool_name not in get_available_tools():
        return False, "Tool is not registered."

    metadata = get_tool_metadata(tool_name)
    if not isinstance(metadata, dict):
        return False, "Tool has no explicit governance metadata."
    if metadata.get("autonomous") is not True:
        return False, "Tool metadata does not permit autonomous execution."
    if metadata.get("risk_level") not in {"read_only", "low"}:
        return False, "Tool risk level is not eligible for autonomous execution."
    if metadata.get("requires_approval") is not False:
        return False, "Tool requires human approval."

    capabilities = metadata.get("capabilities")
    if (
        not isinstance(capabilities, (tuple, list, set, frozenset))
        or not capabilities
        or any(not isinstance(item, str) or not item for item in capabilities)
    ):
        return False, "Tool capability metadata is missing or invalid."

    normalized_capabilities = [item.strip().lower() for item in capabilities]
    if any(
        fragment in capability
        for capability in normalized_capabilities
        for fragment in _AUTONOMOUS_BLOCKED_CAPABILITY_FRAGMENTS
    ):
        return False, "Tool metadata declares a consequential capability."

    autonomy = policy.get("autonomy", {})
    safety = policy.get("safety", {})
    if not isinstance(autonomy, dict) or not isinstance(safety, dict):
        return False, "Autonomy safety policy is malformed."
    if autonomy.get("autonomous_task_execution") is not True:
        return False, "Autonomous execution is disabled by policy."
    if safety.get("require_existing_tool_permissions") is not True:
        return False, "Existing tool permissions are not enforced."
    if safety.get("automatic_dangerous_tool_execution") is not False:
        return False, "Dangerous automatic execution is prohibited."
    if safety.get("require_emergency_stop_check") is not True:
        return False, "Emergency-stop enforcement is not enabled."

    permission_check = getattr(agent, "_tool_allowed", None)
    if not callable(permission_check) or permission_check(tool_name) is not True:
        return False, "Tool permission denied for this account."

    coordinator = getattr(agent, "autonomy", None)
    stop_check = getattr(coordinator, "_check_stop", None)
    if not callable(stop_check):
        return False, "Emergency-stop mechanism is unavailable."
    stop_check()

    return True, "Authorized by dynamic tool metadata and NEXUS policy."


def authorize_autonomous_tool(agent, tool_name):
    """Authorize one dynamically registered tool using its risk metadata."""
    try:
        return _authorize_with_policy(agent, tool_name, _load_policy())
    except Exception as exc:
        return False, f"Autonomous action blocked: {exc}"


def get_autonomous_tools(agent):
    """Return registered tools that pass central governance using one policy read."""
    try:
        from tools.manager import get_available_tools

        available = get_available_tools()
        if not isinstance(available, (list, tuple, set, frozenset)):
            return []
        policy = _load_policy()
        permitted = []
        for name in sorted(set(available)):
            try:
                allowed, _reason = _authorize_with_policy(agent, name, policy)
            except Exception:
                continue
            if allowed is True:
                permitted.append(name)
        return permitted
    except Exception:
        return []
